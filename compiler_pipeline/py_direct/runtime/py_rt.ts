// Python semantics for migrated programs. Ints are BigInt, floats are numbers, lists are arrays.
declare const process: any;

class BaseException {
  msg: any = "";
  str_(): any { return this.msg; }
  repr_(): any { return this.constructor.name + (this.msg === "" ? "()" : "(" + (this instanceof KeyError ? this.msg : py_repr(this.msg)) + ")"); }
  static create(msg: any): any { const made: any = new this(); made.msg = msg; return made; }
}
class Exception extends BaseException {}
class SystemExit extends BaseException { code: any = 0; }
class KeyboardInterrupt extends BaseException {}
class ArithmeticError extends Exception {}
class ZeroDivisionError extends ArithmeticError {}
class OverflowError extends ArithmeticError {}
class LookupError extends Exception {}
class IndexError extends LookupError {}
class KeyError extends LookupError {}
class ValueError extends Exception {}
class UnicodeError extends ValueError {}
class TypeError_ extends Exception {}
class AttributeError extends Exception {}
class RuntimeError extends Exception {}
class NotImplementedError extends RuntimeError {}
class RecursionError extends RuntimeError {}
class AssertionError extends Exception {}
class StopIteration extends Exception {}
class NameError extends Exception {}
class UnboundLocalError extends NameError {}
class OSError extends Exception {}
class SyntaxError extends Exception {}
class PyTrap {
  why: any;
  constructor(why: any) { this.why = why; }
}
function py_trap(why: any): any { throw new PyTrap(why); }
function py_caught(e: any): any {
  if (e instanceof BaseException) return e;
  if (e instanceof RangeError && /call stack/.test(e.message)) return RecursionError.create("maximum recursion depth exceeded");
  throw e;
}
let py_out: any = [];
let py_out_size: any = 0;
function py_flush(): any {
  if (py_out.length) process.stdout.write(py_out.join(""));
  py_out = [];
  py_out_size = 0;
}
function py_put(text: any): any {
  py_out.push(text);
  py_out_size += text.length;
  if (py_out_size > 65536) py_flush();
}
function py_print(...parts: any[]): any { py_put(parts.join(" ") + "\n"); }
function py_print_with(parts: any, sep: any, end: any, error: any): any {
  const text = parts.join(sep) + end;
  if (error) process.stderr.write(text); else py_put(text);
}
function py_print_all(items: any, sep: any, end: any, error: any): any {
  py_print_with(Array.from(items, (x: any) => py_str(x)), sep, end, error);
}
function py_write(text: any, error: any): any {
  if (error) process.stderr.write(text); else py_put(text);
  return BigInt(Array.from(text).length);
}
function py_run(main: any): any {
  let code: any = 0;
  try {
    main();
  } catch (caught: any) {
    if (caught instanceof PyTrap) {
      py_flush();
      process.stderr.write("migrated program stopped: " + caught.why + "\n");
      process.exitCode = 70;
      return;
    }
    const error = py_caught(caught);
    if (error instanceof SystemExit) {
      code = error.code;
      if (error.msg) process.stderr.write(error.msg + "\n");
    } else {
      const text = error.str_();
      process.stderr.write("Traceback (most recent call last):\n" + error.constructor.name.replace(/_$/, "") + (text === "" ? "" : ": " + text) + "\n");
      code = 1;
    }
  }
  py_flush();
  process.exitCode = code;
}
function py_sys_exit(code: any): any { const e = SystemExit.create(""); e.code = Number(BigInt.asUintN(8, code)); throw e; }
function py_sys_exit_message(text: any): any { const e = SystemExit.create(text); e.code = 1; throw e; }
function py_argv(): any { return process.argv.slice(1); }
let py_input_text: any = null;
function py_input(prompt: any): any {
  py_put(prompt);
  if (py_input_text === null) {
    const fs = typeof process.getBuiltinModule === "function" ? process.getBuiltinModule("fs") : require("fs");
    py_input_text = fs.readFileSync(0, "utf8").replace(/\r\n/g, "\n");
  }
  if (py_input_text === "") throw EOFError.create("EOF when reading a line");
  const at = py_input_text.indexOf("\n");
  const line = at < 0 ? py_input_text : py_input_text.slice(0, at);
  py_input_text = at < 0 ? "" : py_input_text.slice(at + 1);
  return line;
}
class EOFError extends Exception {}
function py_bound(value: any, name: any): any {
  if (value === undefined) throw UnboundLocalError.create("cannot access local variable '" + name + "' where it is not associated with a value");
  return value;
}
function py_unwrap(value: any): any { return value === null ? py_trap("None was used as a value") : value; }
function py_or_else(value: any, other: any): any { return value === null ? other : value; }
function py_set_message(e: any, text: any): any { e.msg = text; }
function py_error_message(e: any): any { return e.msg; }
function py_error_str(e: any): any { return e.msg; }
function py_error_repr(e: any): any { return BaseException.prototype.repr_.call(e); }
function py_class_name(e: any): any { return e.constructor.name.replace(/_$/, ""); }

class PyTuple {
  items: any;
  constructor(items: any) { this.items = items; }
  [Symbol.iterator](): any { return this.items[Symbol.iterator](); }
}
class PyBytes {
  items: any;
  constructor(items: any) { this.items = items; }
}
function py_tuple(items: any): any { return new PyTuple(items); }
function py_bytes(items: any): any { return new PyBytes(items); }
function py_key(x: any): any {
  if (typeof x === "bigint") return x;
  if (typeof x === "string") return "s" + x;
  if (typeof x === "boolean") return x ? 1n : 0n;
  if (typeof x === "number") return Number.isInteger(x) ? BigInt(x) : x;
  if (x instanceof PyBytes) return "b" + x.items.join(",");
  if (x instanceof PyTuple) return "t" + x.items.map((y: any) => { const k = py_key(y); return typeof k === "object" && k !== null ? "#" + py_id(k) : typeof k + String(k).length + ":" + String(k); }).join(",");
  return x;
}
const py_ids: any = new WeakMap();
let py_next_id: any = 0;
function py_id(x: any): any {
  if (!py_ids.has(x)) py_ids.set(x, ++py_next_id);
  return py_ids.get(x);
}
function py_has_eq(x: any): any { return x !== null && typeof x === "object" && (x.eq_ !== undefined || x instanceof PyTuple && x.items.some(py_has_eq)); }
class PyDict {
  map: any = new Map();
  factory: any = null;
  counter: any = false;
  size(): any { return this.map.size; }
  slot(key: any): any {
    if (!py_has_eq(key)) return py_key(key);
    for (const [k, entry] of this.map) if (py_item_eq(entry[0], key)) return k;
    return key;
  }
  has(key: any): any { return this.map.has(this.slot(key)); }
  entry(key: any): any { return this.map.get(this.slot(key)); }
  put(key: any, value: any): any {
    const slot = this.slot(key), entry = this.map.get(slot);
    if (entry) entry[1] = value; else this.map.set(slot, [key, value]);
  }
  *entries(): any {
    const size = this.map.size;
    for (const entry of this.map.values()) {
      yield entry;
      if (this.map.size !== size) throw RuntimeError.create("dictionary changed size during iteration");
    }
  }
}
class PySet extends PyDict {}
class PyDeque {
  items: any = [];
  head: any = 0;
  size(): any { return this.items.length - this.head; }
  *[Symbol.iterator](): any {
    const size = this.size();
    for (let i = 0; i < size; i++) {
      yield this.items[this.head + i];
      if (this.size() !== size) throw RuntimeError.create("deque mutated during iteration");
    }
  }
}
function py_dict_of(pairs: any): any { const d = new PyDict(); for (const [k, v] of pairs) d.put(k, v); return d; }
function py_dict_from(pairs: any): any { const d = new PyDict(); for (const p of pairs) d.put(p.items[0], p.items[1]); return d; }
function py_dict_plain(other: any): any { const d = new PyDict(); for (const [k, v] of other.entries()) d.put(k, v); return d; }
function py_dict_copy(other: any): any { const d = py_dict_plain(other); d.factory = other.factory; d.counter = other.counter; return d; }
function py_defaultdict(factory: any): any { const d = new PyDict(); d.factory = factory; return d; }
function py_counter_from(items: any): any { const d = new PyDict(); d.counter = true; py_counter_update(d, items); return d; }
function py_counter_update(d: any, items: any): any { for (const x of items) { const e = d.entry(x); if (e) e[1] += 1n; else d.put(x, 1n); } }
function py_counter_total(d: any): any { let n = 0n; for (const [, v] of d.entries()) n += v; return n; }
function py_counter_most_common(d: any, count: any): any {
  const rows = [...d.entries()].sort((a: any, b: any) => a[1] < b[1] ? 1 : a[1] > b[1] ? -1 : 0);
  return (count === undefined ? rows : rows.slice(0, Math.max(0, Number(count)))).map((e: any) => py_tuple([e[0], e[1]]));
}
function py_counter_add(a: any, b: any): any {
  const out = py_counter_from([]);
  for (const [k, v] of a.entries()) { const e = b.entry(k), n = v + (e ? e[1] : 0n); if (n > 0n) out.put(k, n); }
  for (const [k, v] of b.entries()) if (!a.has(k) && v > 0n) out.put(k, v);
  return out;
}
function py_counter_sub(a: any, b: any): any {
  const out = py_counter_from([]);
  for (const [k, v] of a.entries()) { const e = b.entry(k), n = v - (e ? e[1] : 0n); if (n > 0n) out.put(k, n); }
  for (const [k, v] of b.entries()) if (!a.has(k) && v < 0n) out.put(k, -v);
  return out;
}
function py_dict_get(d: any, key: any): any {
  const entry = d.entry(key);
  if (entry) return entry[1];
  if (d.counter) return 0n;
  if (d.factory === null) throw KeyError.create(py_repr(key));
  const made = d.factory();
  d.put(key, made);
  return made;
}
function py_dict_set(d: any, key: any, value: any): any { d.put(key, value); }
function py_dict_find(d: any, key: any): any { const e = d.entry(key); return e ? e[1] : null; }
function py_dict_find_opt(d: any, key: any): any { const e = d.entry(key); return e ? e[1] : null; }
function py_dict_get_or(d: any, key: any, other: any): any { const e = d.entry(key); return e ? e[1] : other; }
function py_dict_contains(d: any, key: any): any { return d.has(key); }
function py_dict_del(d: any, key: any): any { if (!d.map.delete(d.slot(key)) && !d.counter) throw KeyError.create(py_repr(key)); }
function py_dict_pop(d: any, key: any, other: any): any {
  const e = d.entry(key);
  if (e) { d.map.delete(d.slot(key)); return e[1]; }
  if (other === undefined) throw KeyError.create(py_repr(key));
  return other;
}
function py_dict_pop_opt(d: any, key: any): any { return py_dict_pop(d, key, null); }
function py_dict_popitem(d: any): any {
  const all = [...d.map.entries()];
  if (!all.length) throw KeyError.create("'popitem(): dictionary is empty'");
  d.map.delete(all[all.length - 1][0]);
  return py_tuple(all[all.length - 1][1]);
}
function py_dict_setdefault(d: any, key: any, value: any): any { const e = d.entry(key); if (e) return e[1]; d.put(key, value); return value; }
function py_dict_update(d: any, other: any): any { for (const [k, v] of other.entries()) d.put(k, v); }
function py_dict_or(a: any, b: any): any { const d = py_dict_copy(a); py_dict_update(d, b); return d; }
function py_dict_clear(d: any): any { d.map.clear(); }
function* py_dict_keys(d: any): any { for (const e of d.entries()) yield e[0]; }
function* py_dict_values(d: any): any { for (const e of d.entries()) yield e[1]; }
function* py_dict_items(d: any): any { for (const e of d.entries()) yield py_tuple([e[0], e[1]]); }
function py_set_of(items: any): any { const s = new PySet(); for (const x of items) if (!s.has(x)) s.put(x, true); return s; }
function py_set_from(items: any): any { return py_set_of(items); }
function py_set_add(s: any, x: any): any { if (!s.has(x)) s.put(x, true); }
function py_set_discard(s: any, x: any): any { s.map.delete(s.slot(x)); }
function py_set_remove(s: any, x: any): any { if (!s.map.delete(s.slot(x))) throw KeyError.create(py_repr(x)); }
function py_set_contains(s: any, x: any): any { return s.has(x); }
function py_set_clear(s: any): any { s.map.clear(); }
function py_set_copy(s: any): any { return py_set_of(py_dict_keys(s)); }
function py_set_update(s: any, items: any): any { for (const x of items) py_set_add(s, x); }
function py_set_union(s: any, items: any): any { const out = py_set_copy(s); py_set_update(out, items); return out; }
function py_set_intersection(s: any, items: any): any { const out = py_set_of([]); for (const x of items) if (s.has(x)) py_set_add(out, x); return out; }
function py_set_difference(s: any, items: any): any { const out = py_set_copy(s); for (const x of items) py_set_discard(out, x); return out; }
function py_set_or(a: any, b: any): any { return py_set_union(a, py_dict_keys(b)); }
function py_set_and(a: any, b: any): any { return py_set_intersection(a, py_dict_keys(b)); }
function py_set_sub(a: any, b: any): any { return py_set_difference(a, py_dict_keys(b)); }
function py_set_xor(a: any, b: any): any { return py_set_or(py_set_sub(a, b), py_set_sub(b, a)); }
function py_set_iand(a: any, b: any): any { for (const x of [...py_dict_keys(a)]) if (!b.has(x)) py_set_discard(a, x); }
function py_set_isub(a: any, b: any): any { for (const x of [...py_dict_keys(b)]) py_set_discard(a, x); }
function py_set_ixor(a: any, b: any): any { for (const x of [...py_dict_keys(b)]) if (a.has(x)) py_set_discard(a, x); else py_set_add(a, x); }
function py_set_issubset(a: any, b: any): any { for (const x of py_dict_keys(a)) if (!b.has(x)) return false; return true; }
function py_set_issuperset(a: any, b: any): any { return py_set_issubset(b, a); }
function py_set_isdisjoint(a: any, b: any): any { for (const x of py_dict_keys(a)) if (b.has(x)) return false; return true; }
function py_set_le(a: any, b: any): any { return py_set_issubset(a, b); }
function py_set_ge(a: any, b: any): any { return py_set_issubset(b, a); }
function py_set_lt(a: any, b: any): any { return a.size() < b.size() && py_set_issubset(a, b); }
function py_set_gt(a: any, b: any): any { return py_set_lt(b, a); }
function py_iter_any_order(s: any): any { return s instanceof PySet ? py_dict_keys(s) : py_iter(s); }
function* py_code_points(text: any): any { yield* text; }
// An iterator that a variable holds: a loop that leaves it early must not close it.
function py_held(it: any): any { return { [Symbol.iterator]: () => ({ next: () => it[Symbol.iterator]().next() }) }; }
function py_iter(x: any): any {
  if (x instanceof PyDict) return py_dict_keys(x);
  if (x instanceof PyBytes) return x.items.map(BigInt)[Symbol.iterator]();
  return x[Symbol.iterator]();
}
function py_next(it: any): any { const r = it[Symbol.iterator]().next(); if (r.done) throw StopIteration.create(""); return r.value; }
function py_next_opt(it: any): any { const r = it[Symbol.iterator]().next(); return r.done ? null : r.value; }
function* py_range(start: any, stop: any, step: any): any {
  if (step === 0n) throw ValueError.create("range() arg 3 must not be zero");
  for (let i = start; step > 0n ? i < stop : i > stop; i += step) yield i;
}
function* py_enumerate(items: any, start: any): any { let i = start; for (const x of items) yield py_tuple([i++, x]); }
function* py_zip2(a: any, b: any): any {
  const p = a[Symbol.iterator](), q = b[Symbol.iterator]();
  for (;;) { const x = p.next(); if (x.done) return; const y = q.next(); if (y.done) return; yield py_tuple([x.value, y.value]); }
}
function* py_zip3(a: any, b: any, c: any): any {
  const all = [a, b, c].map((x: any) => x[Symbol.iterator]());
  for (;;) { const row: any = []; for (const it of all) { const r = it.next(); if (r.done) return; row.push(r.value); } yield py_tuple(row); }
}
function* py_zip_rows(rows: any): any {
  const all = [...rows];
  const size = all.length ? Math.min(...all.map((r: any) => r.length)) : 0;
  for (let i = 0; i < size; i++) yield py_tuple(all.map((r: any) => r[i]));
}
function* py_map(f: any, items: any): any { for (const x of items) yield f(x); }
function* py_filter(f: any, items: any): any { for (const x of items) if (f(x)) yield x; }
function* py_reversed(items: any): any { const all = [...items]; for (let i = all.length - 1; i >= 0; i--) yield all[i]; }
function py_unpack(items: any, count: any, more: any): any {
  const all = [...items], n = Number(count);
  if (all.length < n) throw ValueError.create("not enough values to unpack (expected " + (more ? "at least " : "") + n + ", got " + all.length + ")");
  if (all.length > n && !more) throw ValueError.create("too many values to unpack (expected " + n + ")");
  return all;
}

function py_at(index: any, size: any, what: any): any {
  const i = index < 0n ? Number(index) + size : Number(index);
  if (i < 0 || i >= size) throw IndexError.create(what);
  return i;
}
function py_list_get(xs: any, i: any): any { return xs[py_at(i, xs.length, "list index out of range")]; }
function py_list_set(xs: any, i: any, x: any): any { xs[py_at(i, xs.length, "list assignment index out of range")] = x; }
function py_list_del(xs: any, i: any): any { xs.splice(py_at(i, xs.length, "list assignment index out of range"), 1); }
function py_vtuple_get(t: any, i: any): any { return t.items[py_at(i, t.items.length, "tuple index out of range")]; }
function py_bytes_get(b: any, i: any): any { return BigInt(b.items[py_at(i, b.items.length, "index out of range")]); }
function py_deque_get(d: any, i: any): any { return d.items[d.head + py_at(i, d.size(), "deque index out of range")]; }
function py_deque_set(d: any, i: any, x: any): any { d.items[d.head + py_at(i, d.size(), "deque index out of range")] = x; }
function py_astral(s: any): any { return /[\ud800-\udfff]/.test(s); }
function py_str_get(s: any, i: any): any {
  if (py_astral(s)) { const cs = Array.from(s); return cs[py_at(i, cs.length, "string index out of range")]; }
  return s[py_at(i, s.length, "string index out of range")];
}
function py_cut(size: any, start: any, stop: any, step: any): any {
  const by = step === null ? 1 : Number(step);
  if (by === 0) throw ValueError.create("slice step cannot be zero");
  const fix = (v: any, other: any) => {
    if (v === null) return other;
    let i = Number(v);
    if (i < 0) i += size;
    return by > 0 ? Math.min(Math.max(i, 0), size) : Math.min(Math.max(i, -1), size - 1);
  };
  return [fix(start, by > 0 ? 0 : size - 1), fix(stop, by > 0 ? size : -1), by];
}
function py_sliced(xs: any, start: any, stop: any, step: any): any {
  const [a, b, by] = py_cut(xs.length, start, stop, step);
  if (by === 1) return xs.slice(a, Math.max(a, b));
  const out: any = [];
  for (let i = a; by > 0 ? i < b : i > b; i += by) out.push(xs[i]);
  return out;
}
function py_list_slice(xs: any, a: any, b: any, c: any): any { return py_sliced(xs, a, b, c); }
function py_vtuple_slice(t: any, a: any, b: any, c: any): any { return py_tuple(py_sliced(t.items, a, b, c)); }
function py_bytes_slice(t: any, a: any, b: any, c: any): any { return py_bytes(py_sliced(t.items, a, b, c)); }
function py_str_slice(s: any, a: any, b: any, c: any): any {
  if (c === null && !py_astral(s)) { const [x, y] = py_cut(s.length, a, b, c); return s.slice(x, Math.max(x, y)); }
  return py_sliced(Array.from(s), a, b, c).join("");
}
function py_list_set_slice(xs: any, a: any, b: any, items: any): any { const all = [...items]; const [x, y] = py_cut(xs.length, a, b, null); xs.splice(x, Math.max(0, y - x), ...all); }
function py_list_from(items: any): any { return [...items]; }
function py_vtuple_from(items: any): any { return py_tuple([...items]); }
function py_deque_from(items: any): any { const d = new PyDeque(); for (const x of items) d.items.push(x); return d; }
function py_list_extend(xs: any, items: any): any { for (const x of [...items]) xs.push(x); }
function py_list_insert(xs: any, i: any, x: any): any { let at = Number(i); if (at < 0) at = Math.max(0, at + xs.length); xs.splice(at, 0, x); }
function py_list_pop(xs: any, i: any): any {
  if (!xs.length) throw IndexError.create("pop from empty list");
  return i === undefined ? xs.pop() : xs.splice(py_at(i, xs.length, "pop index out of range"), 1)[0];
}
function py_list_index(xs: any, x: any, a: any, b: any): any {
  const [from, to] = py_cut(xs.length, a === undefined ? null : a, b === undefined ? null : b, null);
  for (let i = from; i < to; i++) if (py_item_eq(xs[i], x)) return BigInt(i);
  throw ValueError.create(py_repr(x) + " is not in list");
}
function py_vtuple_index(t: any, x: any): any { const i = t.items.findIndex((y: any) => py_item_eq(y, x)); if (i < 0) throw ValueError.create("tuple.index(x): x not in tuple"); return BigInt(i); }
function py_list_remove(xs: any, x: any): any { const i = xs.findIndex((y: any) => py_item_eq(y, x)); if (i < 0) throw ValueError.create("list.remove(x): x not in list"); xs.splice(i, 1); }
function py_list_count(xs: any, x: any): any { let n = 0n; for (const y of xs) if (py_item_eq(y, x)) n++; return n; }
function py_vtuple_count(t: any, x: any): any { return py_list_count(t.items, x); }
function py_list_contains(xs: any, x: any): any { return xs.some((y: any) => py_item_eq(y, x)); }
function py_vtuple_contains(t: any, x: any): any { return py_list_contains(t.items, x); }
function py_iter_contains(items: any, x: any): any { for (const y of items) if (py_item_eq(y, x)) return true; return false; }
function py_list_reverse(xs: any): any { xs.reverse(); }
function py_list_clear(xs: any): any { xs.length = 0; }
function py_list_copy(xs: any): any { return xs.slice(); }
function py_list_concat(a: any, b: any): any { return a.concat(b); }
function py_vtuple_concat(a: any, b: any): any { return py_tuple(a.items.concat(b.items)); }
function py_bytes_concat(a: any, b: any): any { return py_bytes(a.items.concat(b.items)); }
function py_repeated(xs: any, n: any): any { const out: any = []; for (let i = 0n; i < n; i++) for (const x of xs) out.push(x); return out; }
function py_list_repeat(xs: any, n: any): any { return py_repeated(xs, n); }
function py_vtuple_repeat(t: any, n: any): any { return py_tuple(py_repeated(t.items, n)); }
function py_bytes_repeat(t: any, n: any): any { return py_bytes(py_repeated(t.items, n)); }
function py_str_repeat(s: any, n: any): any { return n > 0n ? s.repeat(Number(n)) : ""; }
function py_deque_append(d: any, x: any): any { d.items.push(x); }
function py_deque_appendleft(d: any, x: any): any { if (d.head > 0) d.items[--d.head] = x; else d.items.unshift(x); }
function py_deque_pop(d: any): any { if (!d.size()) throw IndexError.create("pop from an empty deque"); return d.items.pop(); }
function py_deque_popleft(d: any): any {
  if (!d.size()) throw IndexError.create("pop from an empty deque");
  const x = d.items[d.head];
  d.items[d.head++] = undefined;
  if (d.head > 64 && d.head * 2 > d.items.length) { d.items = d.items.slice(d.head); d.head = 0; }
  return x;
}
function py_deque_extend(d: any, items: any): any { for (const x of [...items]) d.items.push(x); }
function py_deque_extendleft(d: any, items: any): any { for (const x of [...items]) py_deque_appendleft(d, x); }
function py_deque_clear(d: any): any { d.items = []; d.head = 0; }
function py_deque_copy(d: any): any { return py_deque_from([...d]); }
function py_deque_reverse(d: any): any { d.items = [...d].reverse(); d.head = 0; }
function py_deque_count(d: any, x: any): any { return py_list_count([...d], x); }
function py_deque_contains(d: any, x: any): any { return py_list_contains([...d], x); }
function py_deque_rotate(d: any, n: any): any {
  const all = [...d];
  if (!all.length) return;
  const by = Number(py_int_mod(n === undefined ? 1n : n, BigInt(all.length)));
  d.items = all.slice(all.length - by).concat(all.slice(0, all.length - by));
  d.head = 0;
}
function py_len(x: any): any {
  if (typeof x === "string") return BigInt(py_astral(x) ? Array.from(x).length : x.length);
  if (Array.isArray(x)) return BigInt(x.length);
  if (x instanceof PyTuple || x instanceof PyBytes) return BigInt(x.items.length);
  return BigInt(x.size());
}
function py_truth(x: any): any {
  if (x === null || x === undefined) return false;
  if (typeof x === "bigint") return x !== 0n;
  if (typeof x === "number") return x !== 0;
  if (typeof x === "boolean") return x;
  return py_len(x) !== 0n;
}
function py_item_eq(a: any, b: any): any {
  if (a === b) return true;
  if (typeof a === "number" && typeof b === "number" && Number.isNaN(a) && Number.isNaN(b)) return true;
  return py_eq(a, b);
}
function py_eq(a: any, b: any): any {
  if (a === b) return true;
  if (a === null || b === null) return false;
  if (typeof a !== "object" || typeof b !== "object") return a == b;
  if (Array.isArray(a)) return a.length === b.length && a.every((x: any, i: any) => py_item_eq(x, b[i]));
  if (a instanceof PyTuple || a instanceof PyBytes) return py_eq(a.items, b.items);
  if (a instanceof PyDeque) return py_eq([...a], [...b]);
  if (a instanceof PySet) return a.size() === b.size() && py_set_issubset(a, b);
  if (a instanceof PyDict) {
    if (a.size() !== b.size()) return false;
    for (const [k, v] of a.entries()) { const e = b.entry(k); if (!e || !py_item_eq(v, e[1])) return false; }
    return true;
  }
  return a.eq_ !== undefined && a.eq_(b);
}
function py_order(a: any, b: any): any {
  if (typeof a === "string") {
    if (a === b) return 0;
    if (!py_astral(a) && !py_astral(b)) return a < b ? -1 : 1;
    const p = Array.from(a, (c: any) => c.codePointAt(0)), q = Array.from(b, (c: any) => c.codePointAt(0));
    for (let i = 0; i < p.length && i < q.length; i++) if (p[i] !== q[i]) return p[i] < q[i] ? -1 : 1;
    return p.length < q.length ? -1 : 1;
  }
  return py_lt(a, b) ? -1 : py_lt(b, a) ? 1 : 0;
}
function py_lt(a: any, b: any): any {
  if (typeof a === "string") return py_order(a, b) < 0;
  if (typeof a !== "object") return a < b;
  const p = Array.isArray(a) ? a : a.items, q = Array.isArray(b) ? b : b.items;
  if (!Array.isArray(p)) return a.lt_(b);
  for (let i = 0; i < p.length && i < q.length; i++) if (!py_eq(p[i], q[i])) return py_lt(p[i], q[i]);
  return p.length < q.length;
}
function py_gt(a: any, b: any): any { return py_lt(b, a); }
function py_le(a: any, b: any): any { return py_lt(a, b) || py_eq(a, b); }
function py_ge(a: any, b: any): any { return py_lt(b, a) || py_eq(a, b); }
function py_same(a: any, b: any): any { return a === b; }
function py_sort(xs: any, key: any, back: any): any {
  const rows = xs.map((x: any) => [key ? key(x) : x, x]);
  if (back) rows.reverse();
  rows.sort((a: any, b: any) => py_lt(a[0], b[0]) ? -1 : py_lt(b[0], a[0]) ? 1 : 0);
  if (back) rows.reverse();
  return rows.map((r: any) => r[1]);
}
function py_sorted(items: any, back: any): any { return py_sort([...items], null, back); }
function py_sorted_by(items: any, key: any, back: any): any { return py_sort([...items], key, back); }
function py_list_sort(xs: any, back: any): any { py_sort(xs, null, back).forEach((x: any, i: any) => { xs[i] = x; }); }
function py_list_sort_by(xs: any, key: any, back: any): any { py_sort(xs, key, back).forEach((x: any, i: any) => { xs[i] = x; }); }
function py_best(items: any, key: any, better: any): any {
  let best: any = null, first = true, top: any = null;
  for (const x of items) {
    const k = key ? key(x) : x;
    if (first || better(k, top)) { best = x; top = k; first = false; }
  }
  return first ? undefined : best;
}
function py_some_best(x: any, name: any): any { if (x === undefined) throw ValueError.create(name + "() iterable argument is empty"); return x; }
function py_min(items: any): any { return py_some_best(py_best(items, null, py_lt), "min"); }
function py_max(items: any): any { return py_some_best(py_best(items, null, py_gt), "max"); }
function py_min_by(items: any, key: any): any { return py_some_best(py_best(items, key, py_lt), "min"); }
function py_max_by(items: any, key: any): any { return py_some_best(py_best(items, key, py_gt), "max"); }
function py_null_if_empty(x: any): any { return x === undefined ? null : x; }
function py_min_opt(items: any): any { return py_null_if_empty(py_best(items, null, py_lt)); }
function py_max_opt(items: any): any { return py_null_if_empty(py_best(items, null, py_gt)); }
function py_min_opt_by(items: any, key: any): any { return py_null_if_empty(py_best(items, key, py_lt)); }
function py_max_opt_by(items: any, key: any): any { return py_null_if_empty(py_best(items, key, py_gt)); }
function py_sum_int(items: any, start: any): any { let n = start; for (const x of items) n += x; return n; }
function py_sum_bool(items: any, start: any): any { let n = start; for (const x of items) if (x) n++; return n; }
function py_sum_num(items: any, start: any): any {
  let whole = typeof start === "bigint" ? start : 0n, total = 0, lost = 0, real = typeof start === "number";
  if (real) total = start;
  for (const x of items) {
    if (!real && typeof x === "bigint") { whole += x; continue; }
    if (!real) { real = true; total = py_int_as_float(whole); }
    const v = Number(x), t = total + v;
    if (typeof x === "number") lost += Math.abs(total) >= Math.abs(v) ? (total - t) + v : (v - t) + total;
    total = t;
  }
  return real ? (lost && Number.isFinite(lost) ? total + lost : total) : whole;
}
function py_sum_float(items: any, start: any): any { return py_sum_num(items, start); }

function py_int_as_float(x: any): any { const n = Number(x); if (!Number.isFinite(n)) throw OverflowError.create("int too large to convert to float"); return n; }
function py_num_as_int(x: any): any { return typeof x === "bigint" ? x : py_trap("a float was used as an int"); }
function py_int_floordiv(a: any, b: any): any {
  if (b === 0n) throw ZeroDivisionError.create("integer division or modulo by zero");
  const q = a / b;
  return (a % b as any) !== 0n && (a < 0n) !== (b < 0n) ? q - 1n : q;
}
function py_int_mod(a: any, b: any): any {
  if (b === 0n) throw ZeroDivisionError.create("integer modulo by zero");
  const r = a % b as any;
  return r !== 0n && (r < 0n) !== (b < 0n) ? r + b : r;
}
function py_int_truediv(a: any, b: any): any {
  if (b === 0n) throw ZeroDivisionError.create("division by zero");
  if (a > 9007199254740992n || a < -9007199254740992n || b > 9007199254740992n || b < -9007199254740992n) return py_trap("division of ints beyond 2**53");
  return Number(a) / Number(b);
}
function py_int_pow(a: any, b: any): any { return b < 0n ? py_trap("a negative exponent makes a float") : a ** b; }
function py_int_lshift(a: any, b: any): any { if (b < 0n) throw ValueError.create("negative shift count"); return a << b; }
function py_int_rshift(a: any, b: any): any { if (b < 0n) throw ValueError.create("negative shift count"); return a >> b; }
function py_int_invert(a: any): any { return ~a; }
function py_bool_and(a: any, b: any): any { return a && b; }
function py_bool_or(a: any, b: any): any { return a || b; }
function py_bool_xor(a: any, b: any): any { return a !== b; }
function py_float_truediv(a: any, b: any): any { if (b === 0) throw ZeroDivisionError.create("float division by zero"); return a / b; }
function py_float_mod(a: any, b: any): any {
  if (b === 0) throw ZeroDivisionError.create("float modulo by zero");
  let r = a % b;
  if (r !== 0) { if ((b < 0) !== (r < 0)) r += b; } else r = b < 0 ? -0 : 0;
  return r;
}
function py_float_floordiv(a: any, b: any): any {
  if (b === 0) throw ZeroDivisionError.create("float floor division by zero");
  let r = a % b, d = (a - r) / b;
  if (r !== 0 && (b < 0) !== (r < 0)) d -= 1;
  if (d === 0) return a / b < 0 || Object.is(a / b, -0) ? -0 : 0;
  const f = Math.floor(d);
  return d - f > 0.5 ? f + 1 : f;
}
function py_float_pow(a: any, b: any): any {
  if (a === 0 && b < 0) throw ZeroDivisionError.create("0.0 cannot be raised to a negative power");
  if (a < 0 && Number.isFinite(a) && Number.isFinite(b) && !Number.isInteger(b)) return py_trap("a complex result");
  if (a === 1 || a === -1 && !Number.isFinite(b) && !Number.isNaN(b)) return 1;
  const r = a ** b;
  if (!Number.isFinite(r) && Number.isFinite(a) && Number.isFinite(b)) throw OverflowError.create("(34, 'Numerical result out of range')");
  return r;
}
function py_mixed(a: any, b: any, whole: any, real: any): any { return typeof a === "bigint" && typeof b === "bigint" ? whole(a, b) : real(typeof a === "bigint" ? py_int_as_float(a) : a, typeof b === "bigint" ? py_int_as_float(b) : b); }
function py_num_add(a: any, b: any): any { return py_mixed(a, b, (x: any, y: any) => x + y, (x: any, y: any) => x + y); }
function py_num_sub(a: any, b: any): any { return py_mixed(a, b, (x: any, y: any) => x - y, (x: any, y: any) => x - y); }
function py_num_mul(a: any, b: any): any { return py_mixed(a, b, (x: any, y: any) => x * y, (x: any, y: any) => x * y); }
function py_num_truediv(a: any, b: any): any { return py_mixed(a, b, py_int_truediv, py_float_truediv); }
function py_num_floordiv(a: any, b: any): any { return py_mixed(a, b, py_int_floordiv, py_float_floordiv); }
function py_num_mod(a: any, b: any): any { return py_mixed(a, b, py_int_mod, py_float_mod); }
function py_num_neg(a: any): any { return -a; }
function py_abs(a: any): any { return typeof a === "bigint" ? (a < 0n ? -a : a) : Math.abs(a); }
function py_float_to_int(x: any): any {
  if (Number.isNaN(x)) throw ValueError.create("cannot convert float NaN to integer");
  if (!Number.isFinite(x)) throw OverflowError.create("cannot convert float infinity to integer");
  return BigInt(Math.trunc(x));
}
function py_num_to_int(x: any): any { return typeof x === "bigint" ? x : py_float_to_int(x); }
function py_pow_mod(a: any, b: any, m: any): any {
  if (b < 0n) return py_trap("a modular inverse");
  if (m === 0n) throw ValueError.create("pow() 3rd argument cannot be 0");
  let r = 1n, x = py_int_mod(a, m);
  for (; b > 0n; b >>= 1n) { if (b & 1n) r = r * x % m; x = py_int_mod(x * x, m); }
  return py_int_mod(r, m);
}
function py_exact(x: any): any {
  let shift = 0n;
  while (!Number.isInteger(x)) { x *= 2; shift++; }
  return [BigInt(x), 1n << shift];
}
function py_fixed(x: any, digits: any): any {
  if (Math.abs(x) >= 1e300 && digits > 0) return py_fixed(x, 0) + "." + "0".repeat(digits);
  const negative = x < 0 || Object.is(x, -0), [n, d] = py_exact(Math.abs(x));
  const scaled = n * 10n ** BigInt(digits);
  let q = scaled / d;
  const twice = (scaled % d as any) * 2n;
  if (twice > d || twice === d && q % 2n === 1n) q++;
  const text = String(q).padStart(digits + 1, "0");
  return (negative ? "-" : "") + (digits ? text.slice(0, -digits) + "." + text.slice(-digits) : text);
}
function py_round_int(x: any): any {
  py_float_to_int(x);
  return BigInt(py_fixed(x, 0));
}
function py_round_to(x: any, digits: any): any {
  if (!Number.isFinite(x) || digits > 323n) return x;
  if (digits < 0n) {
    const p = 10n ** (0n - digits), [n, d] = py_exact(Math.abs(x)), whole = d * p;
    let q = n / whole;
    const twice = (n % whole as any) * 2n;
    if (twice > whole || twice === whole && q % 2n === 1n) q++;
    return x < 0 || Object.is(x, -0) ? -Number(q * p) : Number(q * p);
  }
  return Number(py_fixed(x, Number(digits)));
}
function py_str_to_int(s: any, base: any): any {
  const wrong = () => ValueError.create("invalid literal for int() with base " + base + ": " + py_repr(s));
  let text = py_str_strip(s).toLowerCase(), b = Number(base), sign = 1n;
  if (/^[+-]/.test(text)) { if (text[0] === "-") sign = -1n; text = text.slice(1); }
  const mark = ({ "0x": 16, "0o": 8, "0b": 2 } as any)[text.slice(0, 2)];
  if (mark && (b === mark || b === 0)) { b = mark; text = text.slice(2).replace(/^_/, ""); }
  else if (b === 0) { b = 10; if (/^0[0_]*[1-9]/.test(text)) throw wrong(); }
  if (!/^[0-9a-z]+(_[0-9a-z]+)*$/.test(text)) throw /[^\x00-\x7f]/.test(text) ? new PyTrap("digits that are not ASCII") : wrong();
  let n = 0n;
  for (const c of text.replace(/_/g, "")) {
    const d = parseInt(c, 36);
    if (d >= b) throw wrong();
    n = n * BigInt(b) + BigInt(d);
  }
  return sign * n;
}
function py_str_to_float(s: any): any {
  const text = py_str_strip(s).toLowerCase();
  const word = text.replace(/^[+-]/, ""), sign = text[0] === "-" ? -1 : 1;
  if (word === "inf" || word === "infinity") return sign * Infinity;
  if (word === "nan") return NaN;
  if (!/^[+-]?(\d+(_\d+)*\.?(\d+(_\d+)*)?|\.\d+(_\d+)*)(e[+-]?\d+(_\d+)*)?$/.test(text)) throw ValueError.create("could not convert string to float: " + py_repr(s));
  return Number(text.replace(/_/g, ""));
}
function py_float_repr(x: any): any {
  if (Number.isNaN(x)) return "nan";
  if (!Number.isFinite(x)) return x > 0 ? "inf" : "-inf";
  if (Object.is(x, -0)) return "-0.0";
  const [m, e] = x.toExponential().split("e"), power = Number(e);
  if (power < -4 || power >= 16) return m + "e" + (power < 0 ? "-" : "+") + String(Math.abs(power)).padStart(2, "0");
  const digits = m.replace(/[-.]/g, "");
  let text: any;
  if (power < 0) text = "0." + "0".repeat(-power - 1) + digits;
  else if (digits.length <= power + 1) text = digits.padEnd(power + 1, "0") + ".0";
  else text = digits.slice(0, power + 1) + "." + digits.slice(power + 1);
  return (x < 0 ? "-" : "") + text;
}
function py_text_repr(s: any): any {
  const quote = s.includes("'") && !s.includes('"') ? '"' : "'";
  let out = quote;
  for (const c of s) {
    const n = c.codePointAt(0);
    if (c === quote || c === "\\") out += "\\" + c;
    else if (c === "\n") out += "\\n";
    else if (c === "\r") out += "\\r";
    else if (c === "\t") out += "\\t";
    else if (n < 32 || n === 127) out += "\\x" + n.toString(16).padStart(2, "0");
    else if (n < 127 || !/[\p{C}\p{Z}]/u.test(c)) out += c;
    else out += n < 256 ? "\\x" + n.toString(16).padStart(2, "0") : n < 65536 ? "\\u" + n.toString(16).padStart(4, "0") : "\\U" + n.toString(16).padStart(8, "0");
  }
  return out + quote;
}
function py_bytes_repr(b: any): any {
  const quote = b.items.includes(39) && !b.items.includes(34) ? '"' : "'";
  return "b" + quote + b.items.map((n: any) => {
    const c = String.fromCharCode(n);
    return c === quote || c === "\\" ? "\\" + c : c === "\n" ? "\\n" : c === "\r" ? "\\r" : c === "\t" ? "\\t" : n < 32 || n > 126 ? "\\x" + n.toString(16).padStart(2, "0") : c;
  }).join("") + quote;
}
function py_repr(x: any): any {
  if (x === null || x === undefined) return "None";
  if (typeof x === "bigint") return String(x);
  if (typeof x === "number") return py_float_repr(x);
  if (typeof x === "boolean") return x ? "True" : "False";
  if (typeof x === "string") return py_text_repr(x);
  if (Array.isArray(x)) return "[" + x.map(py_repr).join(", ") + "]";
  if (x instanceof PyTuple) return "(" + x.items.map(py_repr).join(", ") + (x.items.length === 1 ? ",)" : ")");
  if (x instanceof PyBytes) return py_bytes_repr(x);
  if (x instanceof PyDeque) return "deque([" + [...x].map(py_repr).join(", ") + "])";
  if (x instanceof PySet) return x.size() === 0 ? "set()" : x.size() === 1 ? "{" + py_repr([...py_dict_keys(x)][0]) + "}" : py_trap("the printed order of a set");
  if (x instanceof PyDict) {
    if (x.factory) return py_trap("the text of a defaultdict");
    const rows = x.counter ? py_counter_most_common(x, undefined).map((t: any) => t.items) : [...x.entries()];
    const text = "{" + rows.map((e: any) => py_repr(e[0]) + ": " + py_repr(e[1])).join(", ") + "}";
    return x.counter ? (rows.length ? "Counter(" + text + ")" : "Counter()") : text;
  }
  return x.repr_ ? x.repr_() : py_trap("the address of an object");
}
function py_str(x: any): any {
  if (typeof x === "string") return x;
  return x !== null && typeof x === "object" && x.str_ ? x.str_() : py_repr(x);
}
function py_group(digits: any, mark: any, every: any): any { return digits.replace(new RegExp("\\B(?=(.{" + every + "})+$)", "g"), mark); }
function py_general(x: any, precision: any, sharp: any): any {
  const p = precision === 0 ? 1 : precision;
  if (x === 0) return Object.is(x, -0) ? "-0" : "0";
  const [m, e] = py_scientific(x, p - 1).split("e"), power = Number(e);
  const trim = (t: any) => t.includes(".") && !sharp ? t.replace(/\.?0+$/, "") : t;
  if (power < -4 || power >= p) return trim(m) + "e" + (power < 0 ? "-" : "+") + String(Math.abs(power)).padStart(2, "0");
  return trim(py_fixed(x, Math.max(0, p - 1 - power)));
}
function py_scientific(x: any, digits: any): any {
  if (x === 0) return (Object.is(x, -0) ? "-0" : "0") + (digits ? "." + "0".repeat(digits) : "") + "e+00";
  const [n, d] = py_exact(Math.abs(x));
  let power = Number(x.toExponential().split("e")[1]);
  const at = (e: any) => {
    const up = BigInt(digits - e);
    const a = up > 0n ? n * 10n ** up : n;
    const b = up < 0n ? d * 10n ** (0n - up) : d;
    let q = a / b;
    const twice = (a % b as any) * 2n;
    if (twice > b || twice === b && q % 2n === 1n) q++;
    return String(q);
  };
  let text = at(power);
  if (text.length > digits + 1) text = at(++power);
  return (x < 0 ? "-" : "") + text[0] + (digits ? "." + text.slice(1) : "") + "e" + (power < 0 ? "-" : "+") + String(Math.abs(power)).padStart(2, "0");
}
function py_format(value: any, spec: any): any {
  const m = /^(?:([^])?([<>=^]))?([-+ ])?(#)?(0)?(\d+)?([,_])?(?:\.(\d+))?([a-zA-Z%])?$/u.exec(spec);
  if (!m) return py_trap("format " + spec);
  let fill = m[1] ?? " ", align = m[2] ?? "", kind = m[9] ?? "", sign = m[3] ?? "-", text: any = "", prefix = "";
  const width = Number(m[6] ?? 0), precision = m[8] === undefined ? -1 : Number(m[8]);
  if (typeof value === "string") {
    if (kind && kind !== "s" || m[3] || m[7] || m[5] && !align && false || align === "=") throw ValueError.create("Unknown format code '" + kind + "' for object of type 'str'");
    const cs = Array.from(value);
    text = precision >= 0 ? cs.slice(0, precision).join("") : value;
    if (m[5] && !m[1]) fill = "0";
    align = align || "<";
  } else {
    if (typeof value === "boolean") { if (spec === "") return value ? "True" : "False"; value = value ? 1n : 0n; }
    if (typeof value === "bigint" && /^[eEfFgG%]$/.test(kind)) value = py_int_as_float(value);
    let negative: any;
    if (typeof value === "bigint") {
      if (precision >= 0) throw ValueError.create("Precision not allowed in integer format specifier");
      negative = value < 0n;
      const n = negative ? -value : value;
      if (kind === "c") { text = py_chr(value); align = align || "<"; negative = false; sign = "-"; }
      else {
        const base = ({ "": 10, d: 10, n: 10, x: 16, X: 16, b: 2, o: 8 } as any)[kind];
        if (!base) throw ValueError.create("Unknown format code '" + kind + "' for object of type 'int'");
        text = n.toString(base);
        if (m[7]) text = py_group(text, m[7], base === 10 ? 3 : 4);
        if (m[4] && base !== 10) prefix = "0" + kind;
        if (kind === "X") text = text.toUpperCase();
      }
    } else {
      negative = value < 0 || Object.is(value, -0);
      const x = Math.abs(value);
      if (!/^[eEfFgGn%]?$/.test(kind)) throw ValueError.create("Unknown format code '" + kind + "' for object of type 'float'");
      if (!Number.isFinite(x)) text = (Number.isNaN(x) ? "nan" : "inf") + (kind === "%" ? "%" : "");
      else if (kind === "f" || kind === "F") text = py_fixed(x, precision < 0 ? 6 : precision);
      else if (kind === "%") text = py_fixed(x * 100, precision < 0 ? 6 : precision) + "%";
      else if (kind === "e" || kind === "E") text = py_scientific(x, precision < 0 ? 6 : precision);
      else if (kind) text = py_general(x, precision < 0 ? 6 : precision, m[4]);
      else if (precision < 0) text = py_float_repr(x);
      else {
        text = py_general(x, precision, false);
        if (/e/.test(py_general(x, precision, false)) === false && Number(py_scientific(x, Math.max(0, precision - 1)).split("e")[1]) >= precision - 1 && x !== 0) return py_trap("format " + spec);
        if (!/[.e]/.test(text)) text += ".0";
      }
      if (kind === "E" || kind === "F" || kind === "G") text = text.toUpperCase();
      if (m[7]) { const at = text.search(/[.e%]|$/); text = py_group(text.slice(0, at), m[7], 3) + text.slice(at); }
    }
    prefix = (negative ? "-" : sign === "-" ? "" : sign) + prefix;
    if (m[5] && !align) { align = "="; fill = m[1] ?? "0"; }
    align = align || ">";
    if (align === "=" && fill === "0" && m[7] && prefix.length + text.length < width) {
      const at = text.search(/[.e%]|$/), step = kind === "x" || kind === "X" || kind === "b" || kind === "o" ? 5 : 4;
      let whole = text.slice(0, at).replace(/[,_]/g, "");
      const rest = text.slice(at);
      while (prefix.length + py_group(whole, m[7], step - 1).length + rest.length < width) whole = "0" + whole;
      text = py_group(whole, m[7], step - 1) + rest;
    }
  }
  const room = width - prefix.length - Array.from(text).length;
  if (room <= 0) return prefix + text;
  if (align === "=") return prefix + fill.repeat(room) + text;
  if (align === "<") return prefix + text + fill.repeat(room);
  if (align === ">") return fill.repeat(room) + prefix + text;
  const left = Math.floor(room / 2);
  return fill.repeat(left) + prefix + text + fill.repeat(room - left);
}
function py_bin(n: any): any { return (n < 0n ? "-0b" : "0b") + py_abs(n).toString(2); }
function py_hex(n: any): any { return (n < 0n ? "-0x" : "0x") + py_abs(n).toString(16); }
function py_oct(n: any): any { return (n < 0n ? "-0o" : "0o") + py_abs(n).toString(8); }
function py_ord(s: any): any {
  const cs = Array.from(s);
  if (cs.length !== 1) throw TypeError_.create("ord() expected a character, but string of length " + cs.length + " found");
  return BigInt(s.codePointAt(0));
}
function py_chr(n: any): any {
  if (n < 0n || n > 1114111n) throw ValueError.create("chr() arg not in range(0x110000)");
  if (n >= 55296n && n < 57344n) return py_trap("a lone surrogate");
  return String.fromCodePoint(Number(n));
}
function py_hash(x: any): any {
  if (x === null || x === undefined) return 0n;
  if (typeof x === "boolean") return x ? 1n : 0n;
  if (typeof x === "bigint") {
    const h = BigInt.asIntN(64, x);
    return h === -1n ? -2n : h;
  }
  if (typeof x === "number") {
    if (Number.isNaN(x)) return 0n;
    if (Number.isInteger(x) && Number.isFinite(x)) return py_hash(BigInt(x));
    const buf = new ArrayBuffer(8);
    new DataView(buf).setFloat64(0, x === 0 ? 0 : x);
    const h = BigInt.asIntN(64, new DataView(buf).getBigInt64(0));
    return h === -1n ? -2n : h;
  }
  if (typeof x === "string") {
    let h = 14695981039346656037n;
    for (let i = 0; i < x.length; i++) {
      h = BigInt.asUintN(64, (h ^ BigInt(x.charCodeAt(i))) * 1099511628211n);
    }
    const s = BigInt.asIntN(64, h);
    return s === -1n ? -2n : s;
  }
  if (x instanceof PyBytes) {
    let h = 14695981039346656037n;
    for (const b of x.items) {
      h = BigInt.asUintN(64, (h ^ BigInt(b)) * 1099511628211n);
    }
    const s = BigInt.asIntN(64, h);
    return s === -1n ? -2n : s;
  }
  if (x instanceof PyTuple) {
    let h = 0x345678n;
    for (const item of x.items) {
      h = BigInt.asUintN(64, (h ^ py_hash(item)) * 1000003n);
    }
    const s = BigInt.asIntN(64, h ^ BigInt(x.items.length));
    return s === -1n ? -2n : s;
  }
  if (typeof x === "object" && x.hash_ !== undefined) return x.hash_();
  return BigInt(py_id(x));
}
function py_enum_by_value(members: any, value: any, name: any): any {
  for (const m of members) if (py_eq(m.value, value)) return m;
  throw ValueError.create(py_repr(value) + " is not a valid " + name);
}
function py_enum_by_name(members: any, key: any, name: any): any {
  for (const m of members) if (m.name_ === key) return m;
  throw KeyError.create(py_repr(key));
}

const py_space: any = "[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]";
function py_chars(s: any): any { return new Set(Array.from(s)); }
function py_str_lstrip(s: any, chars: any): any {
  if (chars === undefined) return s.replace(new RegExp("^" + py_space + "+"), "");
  const set = py_chars(chars), cs = Array.from(s);
  let i = 0;
  while (i < cs.length && set.has(cs[i])) i++;
  return cs.slice(i).join("");
}
function py_str_rstrip(s: any, chars: any): any {
  const set = chars === undefined ? null : py_chars(chars), cs = Array.from(s), space = new RegExp(py_space);
  let i = cs.length;
  while (i > 0 && (set ? set.has(cs[i - 1]) : space.test(cs[i - 1] as any))) i--;
  return cs.slice(0, i).join("");
}
function py_str_strip(s: any, chars: any = undefined): any { return py_str_rstrip(py_str_lstrip(s, chars), chars); }
function py_str_split(s: any, sep: any, most: any): any {
  let left = most === undefined || most < 0n ? Infinity : Number(most);
  if (sep === undefined) {
    const out: any = [];
    let rest = py_str_lstrip(s, undefined);
    while (rest !== "") {
      const at = left > 0 ? rest.search(new RegExp(py_space)) : -1;
      if (at < 0) { out.push(left > 0 ? rest : py_str_rstrip(rest, undefined)); break; }
      out.push(rest.slice(0, at));
      left--;
      rest = py_str_lstrip(rest.slice(at), undefined);
    }
    return out;
  }
  if (sep === "") throw ValueError.create("empty separator");
  const out: any = [];
  let at = 0;
  while (left-- > 0) { const i = s.indexOf(sep, at); if (i < 0) break; out.push(s.slice(at, i)); at = i + sep.length; }
  out.push(s.slice(at));
  return out;
}
function py_str_rsplit(s: any, sep: any, most: any): any {
  if (most === undefined || most < 0n) return py_str_split(s, sep, undefined);
  if (sep === undefined) return py_trap("rsplit by spaces with a limit");
  if (sep === "") throw ValueError.create("empty separator");
  const out: any = [];
  let end = s.length;
  for (let left = Number(most); left > 0; left--) { const i = end < sep.length ? -1 : s.lastIndexOf(sep, end - sep.length); if (i < 0) break; out.unshift(s.slice(i + sep.length, end)); end = i; }
  out.unshift(s.slice(0, end));
  return out;
}
function py_str_splitlines(s: any): any { const out = s.split(/\r\n|[\n\r\x0b\x0c\x1c-\x1e\x85\u2028\u2029]/); if (out[out.length - 1] === "") out.pop(); return out; }
function py_str_join(s: any, items: any): any { return [...items].join(s); }
function py_str_replace(s: any, a: any, b: any, most: any): any {
  let left = most === undefined || most < 0n ? Infinity : Number(most);
  if (a === "") {
    const cs = Array.from(s);
    let out = "";
    for (let i = 0; i <= cs.length; i++) { if (left-- > 0) out += b; out += cs[i] ?? ""; }
    return out;
  }
  if (left === Infinity) return s.split(a).join(b);
  return py_str_split(s, a, BigInt(left)).join(b);
}
function py_found(s: any, sub: any, a: any, b: any, last: any): any {
  const wide = py_astral(s) || py_astral(sub), cs: any = wide ? Array.from(s) : s, size = cs.length;
  const [from, to] = py_cut(size, a === undefined ? null : a, b === undefined ? null : b, null);
  if (a !== undefined && a > BigInt(size)) return -1;
  const part = wide ? cs.slice(from, to).join("") : s.slice(from, Math.max(from, to));
  if (to < from) return -1;
  const i = last ? part.lastIndexOf(sub) : part.indexOf(sub);
  return i < 0 ? -1 : from + (wide ? Array.from(part.slice(0, i)).length : i);
}
function py_str_find(s: any, sub: any, a: any, b: any): any { return BigInt(py_found(s, sub, a, b, false)); }
function py_str_rfind(s: any, sub: any, a: any, b: any): any { return BigInt(py_found(s, sub, a, b, true)); }
function py_must_find(i: any): any { if (i < 0) throw ValueError.create("substring not found"); return BigInt(i); }
function py_str_index(s: any, sub: any, a: any, b: any): any { return py_must_find(py_found(s, sub, a, b, false)); }
function py_str_rindex(s: any, sub: any, a: any, b: any): any { return py_must_find(py_found(s, sub, a, b, true)); }
function py_str_count(s: any, sub: any, a: any, b: any): any {
  const wide = py_astral(s) || py_astral(sub), cs: any = wide ? Array.from(s) : s, size = cs.length;
  const [from, to] = py_cut(size, a === undefined ? null : a, b === undefined ? null : b, null);
  if (a !== undefined && a > BigInt(size) || to < from) return 0n;
  const part = a === undefined ? s : (wide ? cs.slice(from, to).join("") : s.slice(from, to));
  return sub === "" ? BigInt(to - from) + 1n : BigInt(part.split(sub).length - 1);
}
function py_str_contains(s: any, sub: any): any { return s.includes(sub); }
function py_str_startswith(s: any, sub: any, a: any): any { return a === undefined ? s.startsWith(sub) : a <= py_len(s) && py_str_slice(s, a, null, null).startsWith(sub); }
function py_str_endswith(s: any, sub: any): any { return s.endsWith(sub); }
function py_str_removeprefix(s: any, sub: any): any { return s.startsWith(sub) ? s.slice(sub.length) : s; }
function py_str_removesuffix(s: any, sub: any): any { return sub !== "" && s.endsWith(sub) ? s.slice(0, -sub.length) : s; }
function py_str_partition(s: any, sep: any): any { if (sep === "") throw ValueError.create("empty separator"); const i = s.indexOf(sep); return py_tuple(i < 0 ? [s, "", ""] : [s.slice(0, i), sep, s.slice(i + sep.length)]); }
function py_str_rpartition(s: any, sep: any): any { if (sep === "") throw ValueError.create("empty separator"); const i = s.lastIndexOf(sep); return py_tuple(i < 0 ? ["", "", s] : [s.slice(0, i), sep, s.slice(i + sep.length)]); }
function py_str_upper(s: any): any { return s.toUpperCase(); }
function py_str_lower(s: any): any { return s.toLowerCase(); }
function py_ascii(s: any): any { return /[^\x00-\x7f]/.test(s) ? py_trap("this text method on text that is not ASCII") : s; }
function py_str_casefold(s: any): any { return py_ascii(s).toLowerCase(); }
function py_str_swapcase(s: any): any { return py_ascii(s).replace(/[a-zA-Z]/g, (c: any) => c < "a" ? c.toLowerCase() : c.toUpperCase()); }
function py_str_capitalize(s: any): any { return py_ascii(s).slice(0, 1).toUpperCase() + s.slice(1).toLowerCase(); }
function py_str_title(s: any): any { return py_ascii(s).replace(/[a-zA-Z]+/g, (w: any) => w[0].toUpperCase() + w.slice(1).toLowerCase()); }
function py_str_isdigit(s: any): any { return /^[0-9]+$/.test(s) || s !== "" && /^[\d\p{N}]+$/u.test(s) && py_trap("digits that are not ASCII"); }
function py_str_isdecimal(s: any): any { return /^\p{Nd}+$/u.test(s); }
function py_str_isnumeric(s: any): any { return py_str_isdigit(s); }
function py_str_isalpha(s: any): any { return /^\p{L}+$/u.test(s); }
function py_str_isalnum(s: any): any { return /^[\p{L}\p{N}]+$/u.test(s); }
function py_str_isspace(s: any): any { return s !== "" && py_str_strip(s) === ""; }
function py_str_isupper(s: any): any { return /[A-Z]/.test(py_ascii(s)) && !/[a-z]/.test(s); }
function py_str_islower(s: any): any { return /[a-z]/.test(py_ascii(s)) && !/[A-Z]/.test(s); }
function py_pad(s: any, width: any, fill: any): any {
  const c = fill === undefined ? " " : fill;
  if (Array.from(c).length !== 1) throw TypeError_.create("The fill character must be exactly one character long");
  return [Math.max(0, Number(width - py_len(s))), c];
}
function py_str_ljust(s: any, width: any, fill: any): any { const [n, c] = py_pad(s, width, fill); return s + c.repeat(n); }
function py_str_rjust(s: any, width: any, fill: any): any { const [n, c] = py_pad(s, width, fill); return c.repeat(n) + s; }
function py_str_center(s: any, width: any, fill: any): any {
  const [n, c] = py_pad(s, width, fill), left = Math.floor(n / 2) + (n & Number(width) & 1);
  return c.repeat(left) + s + c.repeat(n - left);
}
function py_str_zfill(s: any, width: any): any { const n = Math.max(0, Number(width - py_len(s))), sign = /^[+-]/.test(s) ? s[0] : ""; return sign + "0".repeat(n) + s.slice(sign.length); }
function py_str_expandtabs(s: any, size: any): any {
  const every = size === undefined ? 8 : Number(size);
  let out = "", at = 0;
  for (const c of s) {
    if (c === "\t") { const n = every > 0 ? every - at % every : 0; out += " ".repeat(n); at += n; }
    else { out += c; at = c === "\n" || c === "\r" ? 0 : at + 1; }
  }
  return out;
}
function py_str_encode_utf8(s: any): any {
  const out: any = [];
  for (const c of s) {
    const n: any = c.codePointAt(0);
    if (n < 128) out.push(n);
    else if (n < 2048) out.push(192 | n >> 6, 128 | n & 63);
    else if (n < 65536) out.push(224 | n >> 12, 128 | n >> 6 & 63, 128 | n & 63);
    else out.push(240 | n >> 18, 128 | n >> 12 & 63, 128 | n >> 6 & 63, 128 | n & 63);
  }
  return py_bytes(out);
}
function py_encode_below(s: any, limit: any, name: any): any {
  const cs = Array.from(s, (c: any) => c.codePointAt(0)), at = cs.findIndex((n: any) => n >= limit);
  if (at >= 0) return py_trap("text that " + name + " cannot hold");
  return py_bytes(cs);
}
function py_str_encode_ascii(s: any): any { return py_encode_below(s, 128, "ascii"); }
function py_str_encode_latin1(s: any): any { return py_encode_below(s, 256, "latin-1"); }
function py_bytes_decode_latin1(b: any): any { return b.items.map((n: any) => String.fromCharCode(n)).join(""); }
function py_bytes_decode_ascii(b: any): any { return b.items.some((n: any) => n > 127) ? py_trap("bytes that are not ascii") : py_bytes_decode_latin1(b); }
function py_bytes_decode_utf8(b: any): any {
  try { return decodeURIComponent(b.items.map((n: any) => "%" + n.toString(16).padStart(2, "0")).join("")); } catch { return py_trap("bytes that are not UTF-8"); }
}
function py_bytes_hex(b: any): any { return b.items.map((n: any) => n.toString(16).padStart(2, "0")).join(""); }

function py_domain(x: any, bad: any): any { if (bad) throw ValueError.create("math domain error"); return x; }
function py_math_sqrt(x: any): any { return py_domain(Math.sqrt(x), x < 0); }
function py_math_exp(x: any): any { const r = Math.exp(x); if (r === Infinity && Number.isFinite(x)) throw OverflowError.create("math range error"); return r; }
function py_math_log(x: any, base: any): any { py_domain(0, x <= 0); if (base === undefined) return Math.log(x); py_domain(0, base <= 0); return py_float_truediv(Math.log(x), Math.log(base)); }
function py_math_log2(x: any): any { return py_domain(Math.log2(x), x <= 0); }
function py_math_log10(x: any): any { return py_domain(Math.log10(x), x <= 0); }
function py_math_log1p(x: any): any { return py_domain(Math.log1p(x), x <= -1); }
function py_math_expm1(x: any): any { return Math.expm1(x); }
function py_math_sin(x: any): any { return py_domain(Math.sin(x), !Number.isFinite(x) && !Number.isNaN(x)); }
function py_math_cos(x: any): any { return py_domain(Math.cos(x), !Number.isFinite(x) && !Number.isNaN(x)); }
function py_math_tan(x: any): any { return py_domain(Math.tan(x), !Number.isFinite(x) && !Number.isNaN(x)); }
function py_math_asin(x: any): any { return py_domain(Math.asin(x), Math.abs(x) > 1); }
function py_math_acos(x: any): any { return py_domain(Math.acos(x), Math.abs(x) > 1); }
function py_math_atan(x: any): any { return Math.atan(x); }
function py_math_sinh(x: any): any { return Math.sinh(x); }
function py_math_cosh(x: any): any { return Math.cosh(x); }
function py_math_tanh(x: any): any { return Math.tanh(x); }
function py_math_degrees(x: any): any { return x * (180 / Math.PI); }
function py_math_radians(x: any): any { return x * (Math.PI / 180); }
function py_math_fabs(x: any): any { return Math.abs(x); }
function py_math_pow(a: any, b: any): any { py_domain(0, a === 0 && b < 0 || a < 0 && Number.isFinite(a) && Number.isFinite(b) && !Number.isInteger(b)); return a === 1 ? 1 : a ** b; }
function py_math_atan2(a: any, b: any): any { return Math.atan2(a, b); }
function py_math_hypot(a: any, b: any): any { return Math.hypot(a, b); }
function py_math_fmod(a: any, b: any): any { return py_domain(a % b, b === 0 || !Number.isFinite(a) && !Number.isNaN(a)); }
function py_math_copysign(a: any, b: any): any { return b < 0 || Object.is(b, -0) ? -Math.abs(a) : Math.abs(a); }
function py_math_floor(x: any): any { return py_float_to_int(Math.floor(x)); }
function py_math_ceil(x: any): any { return py_float_to_int(Math.ceil(x)); }
function py_math_trunc(x: any): any { return py_float_to_int(x); }
function py_math_isqrt(n: any): any {
  if (n < 0n) throw ValueError.create("isqrt() argument must be nonnegative");
  if (n < 2n) return n;
  let x = 1n << BigInt(n.toString(2).length + 1 >> 1);
  for (;;) { const y = x + n / x >> 1n; if (y >= x) return x; x = y; }
}
function py_math_gcd(a: any, b: any): any { a = py_abs(a); b = py_abs(b); while (b) [a, b] = [b, a % b]; return a; }
function py_math_lcm(a: any, b: any): any { return a === 0n || b === 0n ? 0n : py_abs(a / py_math_gcd(a, b) * b); }
function py_math_factorial(n: any): any { if (n < 0n) throw ValueError.create("factorial() not defined for negative values"); let r = 1n; for (let i = 2n; i <= n; i++) r *= i; return r; }
function py_math_perm(n: any, k: any): any { if (n < 0n || k < 0n) throw ValueError.create((n < 0n ? "n" : "k") + " must be a non-negative integer"); if (k > n) return 0n; let r = 1n; for (let i = 0n; i < k; i++) r *= n - i; return r; }
function py_math_comb(n: any, k: any): any { const p = py_math_perm(n, k); return p / py_math_factorial(k > n ? 0n : k); }
function py_math_isnan(x: any): any { return Number.isNaN(x); }
function py_math_isinf(x: any): any { return x === Infinity || x === -Infinity; }
function py_math_isfinite(x: any): any { return Number.isFinite(x); }
function py_math_isclose(a: any, b: any): any { return a === b || Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= 1e-9 * Math.max(Math.abs(a), Math.abs(b)); }
function py_byte(n: any): any { if (n < 0n || n > 255n) throw ValueError.create("byte must be in range(0, 256)"); return n; }
function py_bytearray_zero(n: any): any { if (n < 0n) throw ValueError.create("negative count"); return new Array(Number(n)).fill(0n); }
function py_bytearray_from(items: any): any { return Array.from(items, py_byte); }
function py_bytearray_append(xs: any, n: any): any { xs.push(py_byte(n)); }
function py_bytearray_extend(xs: any, items: any): any { for (const n of [...items]) xs.push(py_byte(n)); }
function py_bytearray_set(xs: any, i: any, n: any): any { py_list_set(xs, i, py_byte(n)); }
function py_bytes_zero(n: any): any { return py_bytes(py_bytearray_zero(n).map(Number)); }
function py_bytes_from(items: any): any {
  return py_bytes(Array.from(items, (n: any) => { if (n < 0n || n > 255n) throw ValueError.create("bytes must be in range(0, 256)"); return Number(n); }));
}

// ---- re (Python-compatible regex subset) & json.loads ----
class PyMatch {
  groups_: any;
  starts_: any;
  ends_: any;
  names_: any;
  constructor(groups: any, starts: any, ends: any, names: any) {
    this.groups_ = groups; this.starts_ = starts; this.ends_ = ends; this.names_ = names;
  }
  group(idx: any = 0n): any {
    const i = typeof idx === "string" ? this.names_[idx] : Number(idx);
    if (i === undefined || i < 0 || i >= this.groups_.length) throw IndexError.create("no such group");
    return this.groups_[i] === undefined ? "" : this.groups_[i];
  }
  group_opt(idx: any = 0n): any {
    const i = typeof idx === "string" ? this.names_[idx] : Number(idx);
    if (i === undefined || i < 0 || i >= this.groups_.length) throw IndexError.create("no such group");
    return this.groups_[i] === undefined ? null : this.groups_[i];
  }
  groups(def: any = ""): any {
    return py_tuple(this.groups_.slice(1).map((g: any) => g === undefined ? def : g));
  }
  groupdict(def: any = ""): any {
    const d = new PyDict();
    for (const [k, i] of Object.entries(this.names_)) d.put(k, this.groups_[Number(i)] === undefined ? def : this.groups_[Number(i)]);
    return d;
  }
  start(idx: any = 0n): any {
    const i = typeof idx === "string" ? this.names_[idx] : Number(idx);
    if (i === undefined || i < 0 || i >= this.starts_.length) throw IndexError.create("no such group");
    return BigInt(this.starts_[i]);
  }
  end(idx: any = 0n): any {
    const i = typeof idx === "string" ? this.names_[idx] : Number(idx);
    if (i === undefined || i < 0 || i >= this.ends_.length) throw IndexError.create("no such group");
    return BigInt(this.ends_[i]);
  }
  span(idx: any = 0n): any { return py_tuple([this.start(idx), this.end(idx)]); }
}
function py_re_prep(pattern: any, flags: any): any {
  const verbose = (flags & 64) !== 0;
  let cleaned = "";
  let inClass = false;
  for (let i = 0; i < pattern.length; i++) {
    const ch = pattern[i];
    if (ch === "\\" && i + 1 < pattern.length) {
      const nx = pattern[i + 1];
      if (!inClass && nx === "A") { cleaned += "^"; i++; continue; }
      if (!inClass && nx === "Z") { cleaned += "$"; i++; continue; }
      cleaned += ch + nx; i++; continue;
    }
    if (ch === "[" && !inClass) { inClass = true; cleaned += ch; continue; }
    if (ch === "]" && inClass) { inClass = false; cleaned += ch; continue; }
    if (verbose && !inClass) {
      if (ch === "#") { while (i < pattern.length && pattern[i] !== "\n") i++; continue; }
      if (ch === " " || ch === "\t" || ch === "\n" || ch === "\r" || ch === "\f" || ch === "\v") continue;
    }
    cleaned += ch;
  }
  const names: any = {};
  let groupIdx = 0;
  let src = "";
  inClass = false;
  for (let i = 0; i < cleaned.length; i++) {
    const ch = cleaned[i];
    if (ch === "\\" && i + 1 < cleaned.length) { src += ch + cleaned[i + 1]; i++; continue; }
    if (ch === "[") { inClass = true; src += ch; continue; }
    if (ch === "]") { inClass = false; src += ch; continue; }
    if (!inClass && ch === "(") {
      if (cleaned.startsWith("(?P<", i)) {
        const end = cleaned.indexOf(">", i + 4);
        if (end < 0) throw ValueError.create("unterminated group name");
        const name = cleaned.slice(i + 4, end);
        groupIdx++;
        names[name] = groupIdx;
        src += `(?<${name}>`;
        i = end;
        continue;
      }
      if (cleaned[i + 1] !== "?") groupIdx++;
    }
    src += ch;
  }
  let jsFlags = "d";
  if (flags & 2) jsFlags += "i";
  if (flags & 8) jsFlags += "m";
  if (flags & 16) jsFlags += "s";
  return { src, jsFlags, names };
}
function py_re_make_match(m: any, names: any): any {
  const groups: any = [];
  const starts: any = [];
  const ends: any = [];
  const indices = m.indices || [];
  for (let i = 0; i < m.length; i++) {
    groups.push(m[i]);
    if (indices[i]) { starts.push(indices[i][0]); ends.push(indices[i][1]); }
    else { starts.push(-1); ends.push(-1); }
  }
  return new PyMatch(groups, starts, ends, names);
}
class PyPattern {
  pattern: any;
  flags: any;
  src: any;
  jsFlags: any;
  names: any;
  constructor(pattern: any, flags: any) {
    this.pattern = pattern;
    this.flags = flags;
    const p = py_re_prep(pattern, flags);
    this.src = p.src; this.jsFlags = p.jsFlags; this.names = p.names;
    try { new RegExp(this.src, this.jsFlags); } catch (e: any) { throw ValueError.create("bad regex: " + e.message); }
  }
  match(s: any): any {
    const rx = new RegExp(this.src, this.jsFlags + "y");
    const m = rx.exec(s);
    return m ? py_re_make_match(m, this.names) : null;
  }
  search(s: any): any {
    const rx = new RegExp(this.src, this.jsFlags);
    const m = rx.exec(s);
    return m ? py_re_make_match(m, this.names) : null;
  }
  fullmatch(s: any): any {
    const rx = new RegExp(`(?:${this.src})$`, this.jsFlags + "y");
    const m = rx.exec(s);
    return m && m[0].length === s.length ? py_re_make_match(m, this.names) : null;
  }
  findall(s: any): any {
    const rx = new RegExp(this.src, this.jsFlags + "g");
    const out: any = [];
    let m: any;
    while ((m = rx.exec(s)) !== null) {
      out.push(m.length > 1 ? (m[1] === undefined ? "" : m[1]) : m[0]);
      if (m[0].length === 0) rx.lastIndex++;
    }
    return out;
  }
  sub(repl: any, s: any, count: any = 0n): any {
    const limit = Number(count);
    const rx = new RegExp(this.src, this.jsFlags + "g");
    let done = 0;
    return s.replace(rx, (match: any) => {
      if (limit > 0 && done >= limit) return match;
      done++;
      return repl;
    });
  }
  split(s: any, maxsplit: any = 0n): any {
    const limit = Number(maxsplit);
    if (limit <= 0) return s.split(new RegExp(this.src, this.jsFlags));
    const rx = new RegExp(this.src, this.jsFlags + "g");
    const out: any = [];
    let last = 0, done = 0, m: any;
    while (done < limit && (m = rx.exec(s)) !== null) {
      out.push(s.slice(last, m.index));
      last = m.index + m[0].length;
      done++;
      if (m[0].length === 0) rx.lastIndex++;
    }
    out.push(s.slice(last));
    return out;
  }
}
function py_re_compile(pattern: any, flags: any = 0n): any { return new PyPattern(String(pattern), Number(flags)); }
function py_re_match(pattern: any, s: any, flags: any = 0n): any { return py_re_compile(pattern, flags).match(String(s)); }
function py_re_search(pattern: any, s: any, flags: any = 0n): any { return py_re_compile(pattern, flags).search(String(s)); }
function py_re_fullmatch(pattern: any, s: any, flags: any = 0n): any { return py_re_compile(pattern, flags).fullmatch(String(s)); }
function py_re_findall(pattern: any, s: any, flags: any = 0n): any { return py_re_compile(pattern, flags).findall(String(s)); }
function py_re_sub(pattern: any, repl: any, s: any, count: any = 0n, flags: any = 0n): any { return py_re_compile(pattern, flags).sub(String(repl), String(s), count); }
function py_re_split(pattern: any, s: any, maxsplit: any = 0n, flags: any = 0n): any { return py_re_compile(pattern, flags).split(String(s), maxsplit); }
function py_json_parse_strict(s: any): any {
  try { return JSON.parse(s); } catch (e: any) { throw ValueError.create("invalid JSON: " + e.message); }
}
function py_json_loads_str(s: any): any {
  const v = py_json_parse_strict(String(s));
  if (typeof v !== "string") throw ValueError.create("expected JSON string");
  return v;
}
function py_json_loads_list_str(s: any): any {
  const v = py_json_parse_strict(String(s));
  if (!Array.isArray(v) || !v.every((x: any) => typeof x === "string")) throw ValueError.create("expected JSON string array");
  return v;
}
function py_json_loads_list_int(s: any): any {
  const v = py_json_parse_strict(String(s));
  if (!Array.isArray(v) || !v.every((x: any) => typeof x === "number" && Number.isInteger(x))) throw ValueError.create("expected JSON int array");
  return v.map((x: any) => BigInt(x));
}
function py_json_loads_dict_str(s: any): any {
  const v = py_json_parse_strict(String(s));
  if (v === null || typeof v !== "object" || Array.isArray(v)) throw ValueError.create("expected JSON object");
  const d = new PyDict();
  for (const [k, val] of Object.entries(v)) {
    if (typeof val !== "string") throw ValueError.create("expected string value in JSON object");
    d.put(k, val);
  }
  return d;
}
function py_json_loads_dict_int(s: any): any {
  const v = py_json_parse_strict(String(s));
  if (v === null || typeof v !== "object" || Array.isArray(v)) throw ValueError.create("expected JSON object");
  const d = new PyDict();
  for (const [k, val] of Object.entries(v)) {
    if (typeof val !== "number" || !Number.isInteger(val)) throw ValueError.create("expected int value in JSON object");
    d.put(k, BigInt(val));
  }
  return d;
}
