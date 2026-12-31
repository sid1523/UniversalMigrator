using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Numerics;
using System.Text;
using System.Threading;

/// <summary>JavaScript values and operators. A value is UNDEF, NULL, bool, double, string, BigInteger, Sym or Obj.</summary>
public static class Js {
    /// <summary>Always true; it keeps the compiler from calling the code behind a jump unreachable.</summary>
    public static bool T = true;
    public static string[] argv = { };

    sealed class Named { readonly string s; public Named(string s) { this.s = s; } public override string ToString() { return s; } }
    public static readonly object UNDEF = new Named("undefined"), NULL = new Named("null"), HOLE = new Named("hole");
    static readonly object[] NONE = { };
    static readonly HashSet<string> UNMAPPED = new HashSet<string>("@UNMAPPED@".Split(' '));

    public delegate object Code(Fn fn, object self, object[] args);
    public sealed class Sym { public readonly object text; public Sym(object text) { this.text = text; } }
    /// <summary>A property with an accessor or with other than the usual attributes.</summary>
    public sealed class Prop { public object value, get, set; public int flags; public Prop(object value, int flags) { this.value = value; this.flags = flags; } }

    /// <summary>A dictionary that keeps the order of insertion.</summary>
    public sealed class Props {
        readonly Dictionary<object, int> at = new Dictionary<object, int>(); object[] ks = new object[4], vs = new object[4]; int n;
        public int Count { get { return at.Count; } }
        public object Get(object k) { int i; return at.TryGetValue(k, out i) ? vs[i] : null; }
        public void Put(object k, object v) {
            int i; if (at.TryGetValue(k, out i)) { vs[i] = v; return; }
            if (n == ks.Length) { if (at.Count < n / 2) Pack(); else { Array.Resize(ref ks, n * 2); Array.Resize(ref vs, n * 2); } }
            at[k] = n; ks[n] = k; vs[n++] = v;
        }
        void Pack() { int m = 0; for (int i = 0; i < n; i++) if (ks[i] != null) { ks[m] = ks[i]; vs[m] = vs[i]; at[ks[m]] = m; m++; } for (int i = m; i < n; i++) ks[i] = vs[i] = null; n = m; }
        public bool Remove(object k) { int i; if (!at.TryGetValue(k, out i)) return false; at.Remove(k); ks[i] = null; vs[i] = null; return true; }
        public IEnumerable<KeyValuePair<object, object>> All() { for (int i = 0; i < n; i++) if (ks[i] != null) yield return new KeyValuePair<object, object>(ks[i], vs[i]); }
    }
    public class Obj {
        public Obj proto; public Props props; public string cls = "Object"; public object slot = UNDEF; public bool isFixed;
        public Obj(Obj proto) { this.proto = proto; }
        public virtual object Own(object k) { return props == null ? null : props.Get(k); }
        public void Put(object k, object v) { if (props == null) props = new Props(); props.Put(k, v); }
        public bool Remove(object k) { return props != null && props.Remove(k); }
    }
    public sealed class Arr : Obj {
        public object[] a; public int n, elt; public bool lengthFixed;
        public Arr(object[] a, int n) : base(arrayProto) { this.a = a; this.n = n; cls = "Array"; }
        public void Add(object v) { if (n == a.Length) Array.Resize(ref a, n < 4 ? 8 : n * 2); a[n++] = v; }
        public void Resize(int m) {
            if (m > a.Length) Array.Resize(ref a, Math.Max(m, Math.Min(a.Length * 2, m + 1000)));
            for (int i = n; i < m; i++) a[i] = HOLE; for (int i = m; i < n; i++) a[i] = null;
            n = m;
        }
    }
    public sealed class Fn : Obj {
        public readonly Code code; public readonly object[][] env; public bool fixedPrototype;
        public Fn(Code code, object[][] env) : base(functionProto) { this.code = code; this.env = env; cls = "Function"; }
        public override object Own(object k) {
            object r = base.Own(k);
            if (r == null && !fixedPrototype && "prototype".Equals(k)) { fixedPrototype = true; Obj p = new Obj(objectProto); p.Put("constructor", new Prop(this, 5)); Put("prototype", r = new Prop(p, 1)); }
            return r;
        }
    }
    public sealed class Proxy : Obj { public readonly bool callable; public Proxy(bool c) : base(null) { callable = c; cls = c ? "Function" : "Object"; } }
    /// <summary>Stands for a module or global that the output does not have.</summary>
    public sealed class Missing : Obj { public readonly string name; public Missing(string name) : base(null) { this.name = name; } }
    public sealed class Throw : Exception { public readonly object value; public Throw(object value) { this.value = value; } public override string Message { get { return value is Obj ? "" + get(value, "stack") : "" + value; } } }

    static readonly Obj objectProto = new Obj(null);
    static readonly Fn functionProto = MakeFunctionProto();
    static readonly Arr arrayProto = MakeArrayProto();
    static readonly Obj globalObject = new Obj(objectProto);
    static Fn MakeFunctionProto() { Fn f = new Fn((g, s, a) => UNDEF, new object[0][]); f.proto = objectProto; f.fixedPrototype = true; return f; }
    static Arr MakeArrayProto() { Arr a = new Arr(new object[0], 0); a.proto = objectProto; return a; }
    static readonly Dictionary<string, object> intrinsics = new Dictionary<string, object>();
    static Obj stringProto, numberProto, booleanProto, symbolProto, bigintProto;
    static object toPrimitive, hasInstance;

    public static object trap(object what) { flush(); Console.Error.WriteLine("umig trap: " + what + " has no counterpart in this program"); Console.Error.Flush(); Environment.Exit(70); return UNDEF; }
    static Throw error(string type, string message) { return new Throw(call(intrinsics["error"], UNDEF, type, message)); }
    public static Throw raise(object v) { return new Throw(v); }
    public static object caught(Exception t) {
        Throw e = t as Throw; if (e != null) return e.value;
        if (t is InsufficientExecutionStackException) return error("RangeError", "Maximum call stack size exceeded").value;
        System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(t).Throw(); return null;
    }

    /* ---- values ---- */
    public static object fn(Code code, string name, int length, params object[][] env) { Fn f = new Fn(code, env); f.Put("length", new Prop((double)length, 4)); f.Put("name", new Prop(name, 4)); return f; }
    public static object obj() { return new Obj(objectProto); }
    public static object arr(params object[] items) { return new Arr(items, items.Length); }
    public static object arguments(object[] args) { Obj o = new Obj(objectProto); for (int i = 0; i < args.Length; i++) o.Put(Text(i), args[i]); o.Put("length", new Prop((double)args.Length, 5)); o.Put(intrinsics["@iterator"], new Prop(intrinsics["argumentsIterator"], 5)); o.cls = "Arguments"; return o; }
    public static object arg(object[] a, int i) { return i < a.Length ? a[i] : UNDEF; }
    public static object sloppy(object self) { return self == UNDEF || self == NULL ? globalObject : n_box(self); }
    public static void drop(object v) { }
    public static string cat(params string[] parts) { return string.Concat(parts); }
    public static object push(object arr, object v) { ((Arr)arr).Add(v); return UNDEF; }
    public static object missing(object name) { return new Missing((string)name); }
    public static object bigint(object s) { return BigInteger.Parse((string)s, CultureInfo.InvariantCulture); }
    public static object regex(object source, object flags) { return call(intrinsics["regexp"], UNDEF, source, flags); }
    static string Text(int i) { return i.ToString(CultureInfo.InvariantCulture); }
    public static object n_box(object v) {
        if (v is Obj) return v;
        if (v == UNDEF || v == NULL) return new Obj(objectProto);
        Obj o = new Obj(protoOf(v)); o.slot = v;
        o.cls = v is string ? "String" : v is double ? "Number" : v is bool ? "Boolean" : v is Sym ? "Symbol" : "BigInt";
        string s = v as string; if (s != null) { for (int i = 0; i < s.Length; i++) o.Put(Text(i), new Prop(s.Substring(i, 1), 2)); o.Put("length", new Prop((double)s.Length, 0)); }
        return o;
    }
    static Obj protoOf(object v) { return v is string ? stringProto : v is double ? numberProto : v is bool ? booleanProto : v is Sym ? symbolProto : bigintProto; }

    public static bool truthy(object v) {
        if (v is bool) return (bool)v;
        if (v == UNDEF || v == NULL) return false;
        if (v is double) { double d = (double)v; return d == d && d != 0; }
        string s = v as string; if (s != null) return s.Length > 0;
        if (v is BigInteger) return !((BigInteger)v).IsZero;
        if (v is Missing) trap(((Missing)v).name);
        return true;
    }
    public static bool not(object v) { return !truthy(v); }
    public static bool nullish(object v) { return v == UNDEF || v == NULL; }
    public static bool isUndef(object v) { return v == UNDEF; }
    public static bool upto(object at, int i) { return (double)at <= i; }
    public static object @typeof(object v) {
        if (v is string) return "string"; if (v is double) return "number"; if (v is bool) return "boolean"; if (v == UNDEF) return "undefined"; if (v == NULL) return "object";
        if (v is Fn) return "function"; if (v is Missing) return trap(((Missing)v).name); if (v is Proxy) return ((Proxy)v).callable ? "function" : "object";
        return v is Sym ? "symbol" : v is BigInteger ? "bigint" : "object";
    }
    public static object n_prim(object v, object hint) {
        if (!(v is Obj)) return v;
        if (v is Missing) trap(((Missing)v).name);
        object f = get(v, toPrimitive);
        if (f != UNDEF && f != NULL) { object r = call(f, v, hint); if (r is Obj) throw error("TypeError", "Cannot convert object to primitive value"); return r; }
        bool s = "string".Equals(hint);
        for (int i = 0; i < 2; i++) { f = get(v, s == (i == 0) ? "toString" : "valueOf"); if (f is Fn || f is Proxy) { object r = call(f, v); if (!(r is Obj)) return r; } }
        throw error("TypeError", "Cannot convert object to primitive value");
    }
    static double toNum(object v) {
        if (v is double) return (double)v;
        if (v is string) return parse((string)v);
        if (v is bool) return (bool)v ? 1 : 0;
        if (v == UNDEF) return double.NaN; if (v == NULL) return 0;
        if (v is Sym) throw error("TypeError", "Cannot convert a Symbol value to a number");
        if (v is BigInteger) throw error("TypeError", "Cannot convert a BigInt value to a number");
        return toNum(n_prim(v, "number"));
    }
    static bool isSpace(char c) { return c == ' ' || (c >= 9 && c <= 13) || c == 0xa0 || c == 0xfeff || c == 0x1680 || (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f || c == 0x3000; }
    static int digit(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'z' ? c - 87 : c >= 'A' && c <= 'Z' ? c - 55 : 99; }
    static BigInteger inBase(string s, int r) { BigInteger x = BigInteger.Zero; if (s.Length == 0) throw new FormatException(); foreach (char c in s) { if (digit(c) >= r) throw new FormatException(); x = x * r + digit(c); } return x; }
    static double parse(string s) {
        int a = 0, b = s.Length;
        while (a < b && isSpace(s[a])) a++; while (b > a && isSpace(s[b - 1])) b--;
        if (a == b) return 0;
        s = s.Substring(a, b - a);
        if (s.Length > 2 && s[0] == '0') { char c = char.ToLowerInvariant(s[1]); int r = c == 'x' ? 16 : c == 'o' ? 8 : c == 'b' ? 2 : 0; if (r != 0) { try { return (double)inBase(s.Substring(2), r); } catch (FormatException) { return double.NaN; } } }
        if (s == "Infinity" || s == "+Infinity") return double.PositiveInfinity; if (s == "-Infinity") return double.NegativeInfinity;
        foreach (char c in s) if (!((c >= '0' && c <= '9') || c == '.' || c == 'e' || c == 'E' || c == '+' || c == '-')) return double.NaN;
        double d; return double.TryParse(s, NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint | NumberStyles.AllowExponent, CultureInfo.InvariantCulture, out d) ? d : double.NaN;
    }
    static string numText(double d) {
        if (Math.Abs(d) < 1e15 && d == (long)d) return ((long)d).ToString(CultureInfo.InvariantCulture);
        if (d != d) return "NaN"; if (double.IsInfinity(d)) return d > 0 ? "Infinity" : "-Infinity";
        string neg = d < 0 ? "-" : "", s = null; d = Math.Abs(d);
        for (int p = 0; p < 17; p++) { s = d.ToString("E" + p, CultureInfo.InvariantCulture); if (double.Parse(s, CultureInfo.InvariantCulture) == d) break; }
        int at = s.IndexOf('E'); string digits = s.Substring(0, at).Replace(".", "").TrimEnd('0'); int k = digits.Length, n = int.Parse(s.Substring(at + 1), CultureInfo.InvariantCulture) + 1;
        if (k <= n && n <= 21) return neg + digits + new string('0', n - k);
        if (0 < n && n <= 21) return neg + digits.Substring(0, n) + "." + digits.Substring(n);
        if (-6 < n && n <= 0) return neg + "0." + new string('0', -n) + digits;
        int e = n - 1; return neg + digits[0] + (k > 1 ? "." + digits.Substring(1) : "") + "e" + (e < 0 ? "-" : "+") + Text(Math.Abs(e));
    }
    public static string str(object v) {
        string s = v as string; if (s != null) return s;
        if (v is double) return numText((double)v); if (v is bool) return (bool)v ? "true" : "false";
        if (v is BigInteger || v == UNDEF || v == NULL) return v.ToString();
        if (v is Sym) throw error("TypeError", "Cannot convert a Symbol value to a string");
        return str(n_prim(v, "string"));
    }
    public static object propkey(object k) { if (k is string || k is Sym) return k; if (k is Obj) return propkey(n_prim(k, "string")); return str(k); }

    /* ---- operators ---- */
    public static object add(object a, object b) {
        if (a is double && b is double) return (double)a + (double)b;
        if (a is string && b is string) return string.Concat((string)a, (string)b);
        a = n_prim(a, "default"); b = n_prim(b, "default");
        if (a is string || b is string) return string.Concat(str(a), str(b));
        if (a is BigInteger && b is BigInteger) return (BigInteger)a + (BigInteger)b;
        mixed(a, b); return toNum(a) + toNum(b);
    }
    static void mixed(object a, object b) { if (a is BigInteger || b is BigInteger) throw error("TypeError", "Cannot mix BigInt and other types, use explicit conversions"); }
    static object numeric(object v) { v = n_prim(v, "number"); return v is BigInteger ? v : (object)toNum(v); }
    static object arith(int op, object a, object b) {
        a = numeric(a); b = numeric(b);
        if (a is BigInteger && b is BigInteger) {
            BigInteger p = (BigInteger)a, q = (BigInteger)b;
            if ((op == 2 || op == 3) && q.IsZero) throw error("RangeError", "Division by zero");
            switch (op) {
                case 0: return p - q; case 1: return p * q; case 2: return BigInteger.Divide(p, q); case 3: return BigInteger.Remainder(p, q);
                case 4: if (q.Sign < 0) throw error("RangeError", "Exponent must be non-negative"); return BigInteger.Pow(p, (int)q);
                case 5: return p & q; case 6: return p | q; case 7: return p ^ q; case 8: return q.Sign < 0 ? p >> -(int)q : p << (int)q; case 9: return q.Sign < 0 ? p << -(int)q : p >> (int)q;
                default: throw error("TypeError", "BigInts have no unsigned right shift, use >> instead");
            }
        }
        mixed(a, b); double x = (double)a, y = (double)b;
        unchecked {
            switch (op) {
                case 0: return x - y; case 1: return x * y; case 2: return x / y; case 3: return x % y; case 4: return n_pow(x, y);
                case 5: return (double)(int32(x) & int32(y)); case 6: return (double)(int32(x) | int32(y)); case 7: return (double)(int32(x) ^ int32(y));
                case 8: return (double)(int32(x) << (int32(y) & 31)); case 9: return (double)(int32(x) >> (int32(y) & 31)); default: return (double)((uint)int32(x) >> (int32(y) & 31));
            }
        }
    }
    static int int32(double d) {
        unchecked {
            if (d >= -2147483648.0 && d <= 2147483647.0) return (int)d;
            if (d != d || double.IsInfinity(d)) return 0;
            if (Math.Abs(d) < 9e18) return (int)(long)d;
            BigInteger m = BigInteger.Remainder(new BigInteger(d), 4294967296); return (int)(uint)(m.Sign < 0 ? m + 4294967296 : m);
        }
    }
    public static object sub(object a, object b) { return a is double && b is double ? (object)((double)a - (double)b) : arith(0, a, b); }
    public static object mul(object a, object b) { return a is double && b is double ? (object)((double)a * (double)b) : arith(1, a, b); }
    public static object div(object a, object b) { return arith(2, a, b); }
    public static object mod(object a, object b) { return arith(3, a, b); }
    public static object pow(object a, object b) { return arith(4, a, b); }
    public static object band(object a, object b) { return arith(5, a, b); }
    public static object bor(object a, object b) { return arith(6, a, b); }
    public static object bxor(object a, object b) { return arith(7, a, b); }
    public static object shl(object a, object b) { return arith(8, a, b); }
    public static object shr(object a, object b) { return arith(9, a, b); }
    public static object ushr(object a, object b) { return arith(10, a, b); }
    public static object n_pow(object a, object b) { double x = (double)a, y = (double)b; return y != y || (Math.Abs(x) == 1 && double.IsInfinity(y)) ? double.NaN : Math.Pow(x, y); }
    public static object num(object v) { v = n_prim(v, "number"); if (v is BigInteger) throw error("TypeError", "Cannot convert a BigInt value to a number"); return toNum(v); }
    public static object neg(object v) { v = numeric(v); return v is BigInteger ? -(BigInteger)v : (object)(-(double)v); }
    public static object bitnot(object v) { v = numeric(v); return v is BigInteger ? -(BigInteger)v - 1 : (object)(double)~int32((double)v); }
    public static object inc(object v) { v = numeric(v); return v is BigInteger ? (BigInteger)v + 1 : (object)((double)v + 1); }
    public static object dec(object v) { v = numeric(v); return v is BigInteger ? (BigInteger)v - 1 : (object)((double)v - 1); }

    public static bool seq(object a, object b) {
        if (a is double) return b is double && (double)a == (double)b;
        if (a == b) return true;
        if (a is Obj || b is Obj) return false;
        return a.Equals(b);
    }
    public static bool sne(object a, object b) { return !seq(a, b); }
    public static bool eq(object a, object b) {
        if (nullish(a) || nullish(b)) { if (a is Missing) trap(((Missing)a).name); if (b is Missing) trap(((Missing)b).name); return nullish(a) && nullish(b); }
        if (a.GetType() == b.GetType() || (a is Obj && b is Obj)) return seq(a, b);
        if (a is Obj) return eq(n_prim(a, "default"), b); if (b is Obj) return eq(a, n_prim(b, "default"));
        if (a is Sym || b is Sym) return false;
        if (a is BigInteger || b is BigInteger) { double y = toNum(a is BigInteger ? b : a); BigInteger x = (BigInteger)(a is BigInteger ? a : b); return y == Math.Floor(y) && !double.IsInfinity(y) && new BigInteger(y) == x; }
        return toNum(a) == toNum(b);
    }
    public static bool ne(object a, object b) { return !eq(a, b); }
    static int cmp(object a, object b) { // 2 when the two have no order
        double x, y;
        if (a is double && b is double) { x = (double)a; y = (double)b; return x < y ? -1 : x > y ? 1 : x == y ? 0 : 2; }
        a = n_prim(a, "number"); b = n_prim(b, "number");
        if (a is string && b is string) return Math.Sign(string.CompareOrdinal((string)a, (string)b));
        if (a is BigInteger && b is BigInteger) return Math.Sign(((BigInteger)a).CompareTo((BigInteger)b));
        if (a is BigInteger || b is BigInteger) {
            double o = toNum(a is BigInteger ? b : a); if (o != o) return 2; BigInteger i = (BigInteger)(a is BigInteger ? a : b); int r;
            if (double.IsInfinity(o)) r = o > 0 ? -1 : 1; else { r = Math.Sign(i.CompareTo(new BigInteger(Math.Floor(o)))); if (r == 0 && o != Math.Floor(o)) r = -1; }
            return a is BigInteger ? r : -r;
        }
        x = toNum(a); y = toNum(b); return x < y ? -1 : x > y ? 1 : x == y ? 0 : 2;
    }
    public static bool lt(object a, object b) { return cmp(a, b) == -1; }
    public static bool gt(object a, object b) { return cmp(a, b) == 1; }
    public static bool le(object a, object b) { int c = cmp(a, b); return c == -1 || c == 0; }
    public static bool ge(object a, object b) { int c = cmp(a, b); return c == 1 || c == 0; }
    public static bool instanceOf(object v, object c) {
        if (!(c is Obj)) throw error("TypeError", "Right-hand side of 'instanceof' is not an object");
        if (c is Missing) trap(((Missing)c).name);
        object h = get(c, hasInstance); if (h != UNDEF && h != NULL) return truthy(call(h, c, v));
        if (!callable(c)) throw error("TypeError", "Right-hand side of 'instanceof' is not callable");
        if (!(v is Obj)) return false;
        object p = get(c, "prototype"); if (!(p is Obj)) throw error("TypeError", "Function has non-object prototype '" + str(p) + "' in instanceof check");
        for (object o = n_proto(v); o is Obj; o = n_proto(o)) if (o == p) return true;
        return false;
    }
    public static bool hasProp(object k, object o) { if (!(o is Obj)) throw error("TypeError", "Cannot use 'in' operator to search for '" + str(k) + "' in " + str(o)); return has((Obj)o, propkey(k)); }
    static bool has(Obj o, object k) {
        for (; o != null; o = o.proto) { if (o is Missing) trap(((Missing)o).name); if (o is Proxy) return truthy(call(intrinsics["proxy"], UNDEF, "has", o, k)); if (ownValue(o, k) != null) return true; }
        return false;
    }

    /* ---- properties ---- */
    static int index(object k) { // the array index that a key names, or -1
        string s = k as string; if (s == null) return -1; int n = s.Length; if (n == 0 || n > 9) return -1; int r = 0;
        for (int i = 0; i < n; i++) { char c = s[i]; if (c < '0' || c > '9') return -1; r = r * 10 + c - '0'; }
        return n > 1 && s[0] == '0' ? -1 : r;
    }
    static object ownValue(Obj o, object k) {
        Arr a = o as Arr;
        if (a != null) { int i = index(k); if (i >= 0) return i < a.n && a.a[i] != HOLE ? a.a[i] : null; if ("length".Equals(k)) return new Prop((double)a.n, a.elt > 0 || a.lengthFixed ? 0 : 1); }
        return o.Own(k);
    }
    static string describe(object k) { return k is Sym ? "Symbol(" + ((Sym)k).text + ")" : "" + k; }
    public static object get(object o, object k) {
        if (k is double) {
            double d = (double)k; int i = d >= 0 && d < 2147483647 ? (int)d : -1;
            if (i == d) {
                Arr a = o as Arr; string s;
                if (a != null) { if (i < a.n && a.a[i] != HOLE) { object v = a.a[i]; return v is Prop ? value((Prop)v, o) : v; } }
                else if ((s = o as string) != null) { if (i < s.Length) return one(s[i]); }
            }
        }
        if (o == UNDEF || o == NULL) throw error("TypeError", "Cannot read properties of " + o + " (reading '" + describe(propkey(k)) + "')");
        k = propkey(k);
        if (o is Obj) return n_getWith(o, k, o);
        string t = o as string;
        if (t != null) { if ("length".Equals(k)) return (double)t.Length; int i = index(k); if (i >= 0) return i < t.Length ? one(t[i]) : UNDEF; }
        return n_getWith(protoOf(o), k, o);
    }
    static readonly string[] ONE = Enumerable.Range(0, 256).Select(c => ((char)c).ToString()).ToArray();
    static string one(char c) { return c > 255 ? c.ToString() : ONE[c]; }
    static object value(Prop p, object self) { return p.value ?? (p.get == UNDEF ? UNDEF : call(p.get, self)); }
    public static object n_getWith(object from, object k, object self) {
        for (Obj o = (Obj)from; o != null; o = o.proto) {
            if (o is Proxy) return call(intrinsics["proxy"], UNDEF, "get", o, k, self);
            if (o is Missing) return "__esModule".Equals(k) ? (object)true : k is Sym ? UNDEF : new Missing(((Missing)o).name + "." + k);
            object v = ownValue(o, k); if (v != null) return v is Prop ? value((Prop)v, self) : v;
        }
        return UNDEF;
    }
    public static object set(object o, object k, object v) {
        Arr a = o as Arr;
        if (a != null && k is double) { double d = (double)k; int i = d >= 0 && d < 2147483647 ? (int)d : -1; if (i == d && i < a.n && a.a[i] != HOLE && !(a.a[i] is Prop) && !a.lengthFixed) { a.a[i] = a.elt > 0 ? coerce(a.elt, v) : v; return UNDEF; } }
        if (o == UNDEF || o == NULL) throw error("TypeError", "Cannot set properties of " + o + " (setting '" + describe(propkey(k)) + "')");
        k = propkey(k); if (!(o is Obj)) return UNDEF;
        if (!(bool)n_setWith(o, k, v, o)) throw error("TypeError", ownValue((Obj)o, k) == null ? "Cannot add property " + describe(k) + ", object is not extensible" : "Cannot assign to read only property '" + describe(k) + "' of object");
        return UNDEF;
    }
    public static object n_setWith(object from, object k, object v, object self) {
        for (Obj o = (Obj)from; o != null; o = o.proto) {
            if (o is Proxy) return truthy(call(intrinsics["proxy"], UNDEF, "set", o, k, v, self));
            if (o is Missing) trap(((Missing)o).name);
            object p = ownValue(o, k); if (p == null) continue;
            Prop q = p as Prop;
            if (q != null) { if (q.value == null) { if (q.set == UNDEF) return false; call(q.set, self, v); return true; } if ((q.flags & 1) == 0) return false; if (o == self && !(o is Arr && "length".Equals(k))) { q.value = v; return true; } }
            break;
        }
        return self is Obj && create((Obj)self, k, v);
    }
    static object coerce(int elt, object v) {
        double d = toNum(v);
        unchecked { switch (elt) { case 1: return (double)(int32(d) & 255); case 2: return (double)(sbyte)int32(d); case 3: return d != d ? 0.0 : Math.Round(Math.Max(0, Math.Min(255, d)), MidpointRounding.ToEven); case 4: return (double)(short)int32(d); case 5: return (double)(int32(d) & 65535); case 6: return (double)int32(d); case 7: return (double)(uint)int32(d); case 8: return (double)(float)d; default: return d; } }
    }
    static bool create(Obj o, object k, object v) {
        Arr a = o as Arr;
        if (a != null) {
            int i = index(k);
            if (i >= 0) {
                if (a.elt > 0) { if (i < a.n) a.a[i] = coerce(a.elt, v); return true; }
                if (i >= a.n) { if (a.isFixed || a.lengthFixed) return false; if (i == a.n) { a.Add(v); return true; } if (i > a.n + 50000000) trap("an array with a hole of " + (i - a.n) + " places"); a.Resize(i + 1); }
                else if (a.a[i] == HOLE && a.isFixed) return false;
                a.a[i] = v; return true;
            }
            if ("length".Equals(k)) { double d = toNum(v); if (!(d >= 0) || d != Math.Floor(d) || d > 4294967295.0) throw error("RangeError", "Invalid array length"); if (d > 200000000) trap("an array of " + numText(d) + " places"); if (a.lengthFixed) return false; a.Resize((int)d); return true; }
        }
        if (o.isFixed && o.Own(k) == null) return false;
        o.Put(k, v); return true;
    }
    public static object put(object o, object k, object v) { ((Obj)o).Put(propkey(k), v); return UNDEF; }
    public static object setProtoLit(object o, object p) { if (p is Obj) ((Obj)o).proto = (Obj)p; else if (p == NULL) ((Obj)o).proto = null; return UNDEF; }
    public static object defGet(object o, object k, object f) { return half(o, k, f, true); }
    public static object defSet(object o, object k, object f) { return half(o, k, f, false); }
    static object half(object o, object k, object f, bool get) { k = propkey(k); Prop p = ((Obj)o).Own(k) as Prop; if (p == null || p.value != null) p = new Prop(null, 6) { get = UNDEF, set = UNDEF }; if (get) p.get = f; else p.set = f; ((Obj)o).Put(k, p); return UNDEF; }
    public static bool del(object o, object k) {
        if (o == UNDEF || o == NULL) throw error("TypeError", "Cannot convert undefined or null to object");
        if (!(o is Obj)) return true; k = propkey(k);
        if (o is Proxy) return truthy(call(intrinsics["proxy"], UNDEF, "deleteProperty", o, k));
        object p = ownValue((Obj)o, k); if (p == null) return true;
        if (p is Prop && (((Prop)p).flags & 4) == 0) throw error("TypeError", "Cannot delete property '" + describe(k) + "' of " + str(call(get(objectProto, "toString"), o)));
        if (o is Arr) { int i = index(k); if (i >= 0) { ((Arr)o).a[i] = HOLE; return true; } }
        return ((Obj)o).Remove(k);
    }
    public static object global(object name) { object v = globalObject.Own(name); if (v != null) return v is Prop ? value((Prop)v, globalObject) : v; if (UNMAPPED.Contains((string)name)) return new Missing((string)name); throw error("ReferenceError", name + " is not defined"); }
    public static object globalOr(object name) { object v = globalObject.Own(name); return v != null ? v is Prop ? value((Prop)v, globalObject) : v : UNMAPPED.Contains((string)name) ? new Missing((string)name) : UNDEF; }
    public static object setGlobal(object name, object v) { return set(globalObject, name, v); }
    public static object forIn(object o) {
        Arr r = new Arr(new object[8], 0); if (nullish(o)) return r; HashSet<object> seen = new HashSet<object>();
        for (object p = n_box(o); p is Obj; p = n_proto(p)) {
            if (p is Missing) trap(((Missing)p).name);
            if (p is Proxy) { Arr ks = (Arr)call(get(global("Object"), "keys"), UNDEF, p); for (int i = 0; i < ks.n; i++) if (seen.Add(ks.a[i])) r.Add(ks.a[i]); break; }
            Arr on = (Arr)n_keys(p, 0.0), all = p == o || ((Obj)p).proto == null ? on : (Arr)n_keys(p, 1.0);
            for (int i = 0; i < on.n; i++) if (!seen.Contains(on.a[i])) r.Add(on.a[i]);
            for (int i = 0; i < on.n; i++) seen.Add(on.a[i]); for (int i = 0; i < all.n; i++) seen.Add(all.a[i]);
        }
        return r;
    }
    public static object forNext(object keys, object at) { Arr ks = (Arr)keys; int i = (int)(double)at; return i < ks.n ? ks.a[i] : UNDEF; }

    /* ---- calls ---- */
    static bool callable(object f) { return f is Fn || (f is Proxy && ((Proxy)f).callable); }
    static int depth;
    /// <summary>The depth is counted: .NET runs a catch block on top of the stack that overflowed, which has to leave room for it.</summary>
    static object run(Fn f, object self, object[] args) {
        System.Runtime.CompilerServices.RuntimeHelpers.EnsureSufficientExecutionStack();
        int before = depth++;
        try { if (before == 10400) throw error("RangeError", "Maximum call stack size exceeded"); return f.code(f, self, args); } finally { depth = before; }
    }
    public static object call(object f, object self, params object[] args) {
        Fn g = f as Fn; if (g != null) return run(g, self, args);
        if (f is Missing) return trap(((Missing)f).name);
        if (callable(f)) return call(intrinsics["proxy"], UNDEF, "apply", f, self, arr(args));
        throw error("TypeError", kind(f) + " is not a function");
    }
    static string kind(object f) { return f is string ? "\"" + f + "\"" : f is Obj ? "object" : f is Sym ? "Symbol()" : f is double ? numText((double)f) : f is bool ? str(f) : "" + f; }
    public static object callm(object o, object k, params object[] args) {
        object f = get(o, k); Fn g = f as Fn; if (g != null) return run(g, o, args);
        if (f is Missing || callable(f)) return call(f, o, args);
        throw error("TypeError", describe(propkey(k)) + " is not a function");
    }
    public static object make(object f, params object[] args) { return n_construct(f, arr(args), f); }
    public static object n_construct(object f, object list, object target) {
        Arr args = (Arr)list; object[] a = args.a; if (a.Length != args.n) Array.Resize(ref a, args.n);
        if (f is Missing) return trap(((Missing)f).name);
        if (!callable(f)) throw error("TypeError", kind(f) + " is not a constructor");
        object r; if (f is Proxy) { r = call(intrinsics["proxy"], UNDEF, "construct", f, list, target); if (!(r is Obj)) throw error("TypeError", "proxy [[Construct]] must return an object"); return r; }
        object p = get(target, "prototype"); Obj self = new Obj(p is Obj ? (Obj)p : objectProto); r = run((Fn)f, self, a); return r is Obj ? r : self;
    }
    public static object n_apply(object f, object self, object list) { Arr a = (Arr)list; object[] v = new object[a.n]; for (int i = 0; i < v.Length; i++) v[i] = a.a[i] == HOLE ? UNDEF : a.a[i]; return call(f, self, v); }

    /* ---- what the library in Prelude is built on ---- */
    public static object n_global() { return globalObject; }
    public static object n_objectProto() { return objectProto; }
    public static object n_functionProto() { return functionProto; }
    public static object n_arrayProto() { return arrayProto; }
    public static object n_missing(object name) { return missing(name); }
    public static object n_trap(object what) { return trap(what); }
    public static object n_intrinsic(object name, object v) {
        intrinsics[(string)name] = v;
        switch ((string)name) { case "string": stringProto = (Obj)v; break; case "number": numberProto = (Obj)v; break; case "boolean": booleanProto = (Obj)v; break; case "symbol": symbolProto = (Obj)v; break; case "bigint": bigintProto = (Obj)v; break; case "@toPrimitive": toPrimitive = v; break; case "@hasInstance": hasInstance = v; break; }
        return UNDEF;
    }
    public static object n_objNew(object p) { return new Obj(p as Obj); }
    public static object n_proto(object o) { if (o is Proxy) return call(intrinsics["proxy"], UNDEF, "getPrototypeOf", o); return ((Obj)o).proto ?? NULL; }
    public static object n_setProto(object o, object p) { for (Obj q = p as Obj; q != null; q = q.proto) if (q == o) throw error("TypeError", "Cyclic __proto__ value"); ((Obj)o).proto = p as Obj; return UNDEF; }
    public static object n_keys(object v, object mode) {
        Obj o = (Obj)v; int m = (int)(double)mode; Arr r = new Arr(new object[8], 0), a = o as Arr;
        if (o is Missing) trap(((Missing)o).name);
        if (a != null && m != 2) { for (int i = 0; i < a.n; i++) if (a.a[i] != HOLE && (m == 1 || !(a.a[i] is Prop) || (((Prop)a.a[i]).flags & 2) != 0)) r.Add(Text(i)); if (m == 1) r.Add("length"); }
        if (m == 1 && o is Fn) o.Own("prototype");
        if (o.props == null) return r;
        List<object> late = new List<object>(); List<int> nums = new List<int>();
        foreach (KeyValuePair<object, object> e in o.props.All()) { object k = e.Key; if ((k is Sym) != (m == 2)) continue; if (m == 0 && e.Value is Prop && (((Prop)e.Value).flags & 2) == 0) continue; int i = index(k); if (i >= 0) nums.Add(i); else late.Add(k); }
        nums.Sort(); foreach (int i in nums) r.Add(Text(i)); foreach (object k in late) r.Add(k);
        return r;
    }
    public static object n_getOwn(object o, object k) {
        if (o is Missing) trap(((Missing)o).name);
        object p = ownValue((Obj)o, k); if (p == null) return UNDEF;
        Prop q = p as Prop; if (q == null) return arr(p, true, true, !(o is Arr && ((Arr)o).elt > 0));
        bool e = (q.flags & 2) != 0, c = (q.flags & 4) != 0; return q.value != null ? arr(q.value, (q.flags & 1) != 0, e, c) : arr(UNDEF, false, e, c, q.get, q.set);
    }
    public static object n_define(object v, object k, object val, object flags) {
        Obj o = (Obj)v; int f = (int)(double)flags; Arr a = o as Arr; if (o is Fn && "prototype".Equals(k)) ((Fn)o).fixedPrototype = true;
        if (a != null) { int i = index(k); if (i >= 0) { if (i >= a.n) a.Resize(i + 1); a.a[i] = f == 7 ? val : new Prop(val, f); return UNDEF; } if ("length".Equals(k)) { if (toNum(val) != a.n) create(a, k, val); if ((f & 1) == 0) a.lengthFixed = true; return UNDEF; } }
        o.Put(k, f == 7 ? val : new Prop(val, f)); return UNDEF;
    }
    public static object n_defineAcc(object v, object k, object get, object set, object flags) { Prop p = new Prop(null, (int)(double)flags) { get = get, set = set }; int i = index(k); Arr a = v as Arr; if (a != null && i >= 0) { if (i >= a.n) a.Resize(i + 1); a.a[i] = p; } else ((Obj)v).Put(k, p); return UNDEF; }
    public static object n_ext(object o) { return !((Obj)o).isFixed; }
    public static object n_noExt(object o) { ((Obj)o).isFixed = true; return UNDEF; }
    public static object n_cls(object o) { return o is Obj ? ((Obj)o).cls : ""; }
    public static object n_setCls(object o, object s) { ((Obj)o).cls = (string)s; return UNDEF; }
    public static object n_slot(object o) { return o is Obj ? ((Obj)o).slot : UNDEF; }
    public static object n_setSlot(object o, object v) { ((Obj)o).slot = v; return UNDEF; }
    public static object n_isObj(object v) { return v is Obj; }
    public static object n_isArr(object v) { return v is Arr && ((Arr)v).elt == 0; }
    public static object n_elt(object v) { return v is Arr ? (double)((Arr)v).elt : 0.0; }
    public static object n_typed(object kind, object n) { object[] a = new object[(int)(double)n]; for (int i = 0; i < a.Length; i++) a[i] = 0.0; return new Arr(a, a.Length) { elt = (int)(double)kind, cls = "Typed" }; }
    public static object n_isProxy(object v) { return v is Proxy; }
    public static object n_proxy(object slot, object callable) { return new Proxy((bool)callable) { slot = slot }; }
    public static object n_propKey(object k) { return propkey(k); }
    public static object n_del(object o, object k) { try { return del(o, k); } catch (Throw) { return false; } }
    public static object n_slice(object v, object x, object y) {
        int i = (int)(double)x, j = (int)(double)y; Arr s = v as Arr;
        if (s == null) { Arr r = new Arr(new object[Math.Max(0, j - i)], 0); for (; i < j; i++) r.Add(get(v, (double)i)); return r; }
        j = Math.Min(j, s.n); if (i >= j) return new Arr(new object[0], 0);
        object[] c = new object[j - i]; Array.Copy(s.a, i, c, 0, j - i); for (int q = 0; q < c.Length; q++) if (c[q] is Prop) c[q] = value((Prop)c[q], v);
        return new Arr(c, c.Length);
    }
    public static object n_splice(object v, object at, object del, object items) {
        Arr s = v as Arr, add = (Arr)items; if (s == null) return trap("splice of an object that is not an array");
        int i = (int)(double)at, d = Math.Min((int)(double)del, s.n - i), m = s.n - d + add.n;
        if (s.lengthFixed || s.isFixed) throw error("TypeError", "Cannot add/remove sealed array elements");
        object[] gone = new object[d], a = s.a; Array.Copy(s.a, i, gone, 0, d);
        if (m > a.Length) Array.Resize(ref a, Math.Max(m, a.Length * 2));
        Array.Copy(s.a, i + d, a, i + add.n, s.n - i - d); Array.Copy(add.a, 0, a, i, add.n); for (int q = m; q < s.n; q++) a[q] = null;
        s.a = a; s.n = m; return new Arr(gone, d);
    }
    public static object n_sub(object s, object a, object b) { int i = (int)(double)a; return ((string)s).Substring(i, (int)(double)b - i); }
    public static object n_code(object s, object i) { return (double)((string)s)[(int)(double)i]; }
    public static object n_index(object s, object t, object i) { return (double)((string)s).IndexOf((string)t, (int)(double)i, StringComparison.Ordinal); }
    public static object n_fromCodes(object v) { Arr a = (Arr)v; char[] c = new char[a.n]; for (int i = 0; i < c.Length; i++) c[i] = unchecked((char)int32(toNum(a.a[i]))); return new string(c); }
    static bool cased(char c) { return char.IsUpper(c) || char.IsLower(c); }
    static bool lookedPast(char c) {
        var k = char.GetUnicodeCategory(c);
        return k == System.Globalization.UnicodeCategory.NonSpacingMark || k == System.Globalization.UnicodeCategory.EnclosingMark || k == System.Globalization.UnicodeCategory.Format || k == System.Globalization.UnicodeCategory.ModifierLetter || k == System.Globalization.UnicodeCategory.ModifierSymbol || "'.:\u00b7\u2018\u2019\u2024\u2027".IndexOf(c) >= 0;
    }
    /// <summary>A capital sigma at the end of a word becomes another letter than inside it.</summary>
    static string finalSigmas(string s, string r) {
        char[] d = r.ToCharArray();
        for (int i = s.IndexOf('\u03a3'); i >= 0; i = s.IndexOf('\u03a3', i + 1)) {
            int a = i - 1, b = i + 1; while (a >= 0 && lookedPast(s[a])) a--; while (b < s.Length && lookedPast(s[b])) b++;
            if (a >= 0 && cased(s[a]) && !(b < s.Length && cased(s[b]))) d[i] = '\u03c2';
        }
        return new string(d);
    }
    public static object n_lower(object s) { string r = ((string)s).ToLowerInvariant(); if (((string)s).IndexOf('\u03a3') >= 0) r = finalSigmas((string)s, r); return r.IndexOf('\u0130') >= 0 ? r.Replace("\u0130", "i\u0307") : r; }
    public static object n_upper(object s) { string r = ((string)s).ToUpperInvariant(); return r.IndexOf('\u00df') >= 0 ? r.Replace("\u00df", "SS") : r; }
    public static object n_norm(object s, object f) { string g = (string)f; return ((string)s).Normalize(g == "NFC" ? NormalizationForm.FormC : g == "NFD" ? NormalizationForm.FormD : g == "NFKC" ? NormalizationForm.FormKC : NormalizationForm.FormKD); }
    public static object n_join(object v, object sep) { Arr a = (Arr)v; StringBuilder b = new StringBuilder(); for (int i = 0; i < a.n; i++) { if (i > 0) b.Append((string)sep); b.Append((string)a.a[i]); } return b.ToString(); }
    public static object n_exact(object v) { // the number with 60 decimals, rounded half to even
        double x = (double)v; long bits = BitConverter.DoubleToInt64Bits(x); int e = (int)(bits >> 52 & 2047); BigInteger m = bits & 0xfffffffffffffL; if (e == 0) e++; else m += 1L << 52; e -= 1075;
        m *= BigInteger.Pow(10, 60); if (e >= 0) m <<= e; else { BigInteger r, d = BigInteger.One << -e; m = BigInteger.DivRem(m, d, out r); int c = (r * 2).CompareTo(d); if (c > 0 || (c == 0 && !m.IsEven)) m += 1; }
        string s = m.ToString(CultureInfo.InvariantCulture).PadLeft(61, '0'); return s.Substring(0, s.Length - 60) + "." + s.Substring(s.Length - 60);
    }
    public static object n_math(object id, object v) {
        double x = (double)v;
        switch ((int)(double)id) {
            case 0: return Math.Floor(x); case 1: return Math.Ceiling(x); case 2: return Math.Sqrt(x); case 3: return Math.Cbrt(x); case 4: return Math.Sin(x); case 5: return Math.Cos(x); case 6: return Math.Tan(x); case 7: return Math.Asin(x); case 8: return Math.Acos(x); case 9: return Math.Atan(x); case 10: return Math.Sinh(x); case 11: return Math.Cosh(x); case 12: return Math.Tanh(x); case 13: return Math.Asinh(x); case 14: return Math.Acosh(x); case 15: return Math.Atanh(x);
            case 16: return Math.Exp(x); case 17: return Math.Abs(x) < 1e-5 ? x + x * x / 2 + x * x * x / 6 : Math.Exp(x) - 1; case 18: return Math.Log(x); case 19: return Math.Log2(x); case 20: return Math.Log10(x); case 21: return Math.Abs(x) < 1e-5 ? x - x * x / 2 + x * x * x / 3 : Math.Log(1 + x); default: return (double)(float)x;
        }
    }
    public static object n_atan2(object a, object b) { return Math.Atan2((double)a, (double)b); }
    static readonly Random random = new Random();
    public static object n_random() { return random.NextDouble(); }
    public static object n_sym(object text) { return new Sym(text); }
    public static object n_symDesc(object s) { return ((Sym)s).text; }
    public static object n_bigNum(object v) { return (double)(BigInteger)v; }
    public static object n_bigStr(object v, object r) { BigInteger x = (BigInteger)v; int b = (int)(double)r; if (b == 10) return x.ToString(CultureInfo.InvariantCulture); if (x.IsZero) return "0"; string s = ""; bool neg = x.Sign < 0; x = BigInteger.Abs(x); while (!x.IsZero) { int d = (int)(x % b); s = (char)(d < 10 ? 48 + d : 87 + d) + s; x /= b; } return neg ? "-" + s : s; }
    public static object n_bigFrom(object v) {
        if (v is BigInteger) return v; if (v is bool) return (bool)v ? BigInteger.One : BigInteger.Zero;
        if (v is double) { double d = (double)v; if (d != Math.Floor(d) || double.IsInfinity(d)) throw error("RangeError", "The number " + numText(d) + " cannot be converted to a BigInt because it is not an integer"); return new BigInteger(d); }
        if (v is string) { string s = ((string)v).Trim(), l = s.ToLowerInvariant(); try { if (s == "") return BigInteger.Zero; if (l.StartsWith("0x", StringComparison.Ordinal)) return inBase(s.Substring(2), 16); if (l.StartsWith("0b", StringComparison.Ordinal)) return inBase(s.Substring(2), 2); if (l.StartsWith("0o", StringComparison.Ordinal)) return inBase(s.Substring(2), 8); return s[0] == '-' ? -inBase(s.Substring(1), 10) : inBase(s[0] == '+' ? s.Substring(1) : s, 10); } catch (FormatException) { throw error("SyntaxError", "Cannot convert " + v + " to a BigInt"); } }
        throw error("TypeError", "Cannot convert " + str(v) + " to a BigInt");
    }

    /// <summary>Insertion-ordered table behind Map and Set; removed places stay so that running iterators keep their position.</summary>
    sealed class Table : Obj { public readonly Dictionary<object, int> at = new Dictionary<object, int>(); public object[] ks = new object[8], vs = new object[8]; public int n; public Table() : base(null) { } public int Find(object k) { int i; return at.TryGetValue(Norm(k), out i) ? i : -1; } public static object Norm(object k) { return k is double && (double)k == 0 ? 0.0 : k; } }
    public static object n_map() { return new Table(); }
    public static object n_mapGet(object m, object k) { int i = ((Table)m).Find(k); return i < 0 ? UNDEF : ((Table)m).vs[i]; }
    public static object n_mapIdx(object m, object k) { return (double)((Table)m).Find(k); }
    public static object n_mapSet(object m, object k, object v) { Table t = (Table)m; int i = t.Find(k); if (i >= 0) { t.vs[i] = v; return UNDEF; } if (t.n == t.ks.Length) { Array.Resize(ref t.ks, t.n * 2); Array.Resize(ref t.vs, t.n * 2); } k = Table.Norm(k); t.at[k] = t.n; t.ks[t.n] = k; t.vs[t.n++] = v; return UNDEF; }
    public static object n_mapDel(object m, object k) { Table t = (Table)m; int i = t.Find(k); if (i < 0) return false; t.at.Remove(Table.Norm(k)); t.ks[i] = t.vs[i] = null; return true; }
    public static object n_mapClear(object m) { Table t = (Table)m; t.at.Clear(); Array.Clear(t.ks, 0, t.ks.Length); Array.Clear(t.vs, 0, t.vs.Length); return UNDEF; }
    public static object n_mapSize(object m) { return (double)((Table)m).at.Count; }
    public static object n_mapEnd(object m) { return (double)((Table)m).n; }
    public static object n_mapLive(object m, object i) { return ((Table)m).ks[(int)(double)i] != null; }
    public static object n_mapKey(object m, object i) { return ((Table)m).ks[(int)(double)i]; }
    public static object n_mapVal(object m, object i) { return ((Table)m).vs[(int)(double)i]; }

    /* ---- the outside ---- */
    static readonly Stream stdout = Console.OpenStandardOutput(), stderr = Console.OpenStandardError();
    static readonly StringBuilder pending = new StringBuilder();
    static void flush() { if (pending.Length > 0) { byte[] b = new UTF8Encoding(false).GetBytes(pending.ToString()); stdout.Write(b, 0, b.Length); pending.Clear(); } stdout.Flush(); }
    public static object n_write(object fd, object s) { if ((double)fd == 1) { pending.Append((string)s); if (pending.Length > 8192) flush(); } else { flush(); byte[] b = new UTF8Encoding(false).GetBytes((string)s); stderr.Write(b, 0, b.Length); stderr.Flush(); } return UNDEF; }
    public static object n_exit(object c) { flush(); Environment.Exit((int)(double)c); return UNDEF; }
    public static object n_read(object p) { try { byte[] b; if ("".Equals(p)) { MemoryStream m = new MemoryStream(); Console.OpenStandardInput().CopyTo(m); b = m.ToArray(); } else b = File.ReadAllBytes((string)p); object[] a = new object[b.Length]; for (int i = 0; i < b.Length; i++) a[i] = (double)b[i]; return new Arr(a, a.Length); } catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is ArgumentException) { return UNDEF; } }
    public static object n_save(object p, object v) { Arr a = (Arr)v; byte[] b = new byte[a.n]; for (int i = 0; i < b.Length; i++) b[i] = unchecked((byte)int32(toNum(a.a[i]))); try { File.WriteAllBytes((string)p, b); return true; } catch (Exception e) when (e is IOException || e is UnauthorizedAccessException || e is ArgumentException) { return false; } }
    public static object n_exists(object p) { return File.Exists((string)p) || Directory.Exists((string)p); }
    public static object n_env() { Obj o = new Obj(objectProto); foreach (System.Collections.DictionaryEntry e in Environment.GetEnvironmentVariables()) o.Put(e.Key, e.Value); return o; }
    public static object n_args() { Arr a = new Arr(new object[8], 0); a.Add("dotnet"); a.Add("main"); foreach (string s in argv) a.Add(s); return a; }
    public static object n_platform() { return Path.DirectorySeparatorChar == '\\' ? "win32" : "linux"; }
    public static object n_cwd() { return Directory.GetCurrentDirectory(); }
    static readonly DateTime EPOCH = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
    public static object n_now() { return Math.Floor((DateTime.UtcNow - EPOCH).TotalMilliseconds); }
    static readonly System.Diagnostics.Stopwatch watch = System.Diagnostics.Stopwatch.StartNew();
    public static object n_perf() { return watch.Elapsed.TotalMilliseconds; }
    public static object n_sleep(object ms) { flush(); Thread.Sleep((int)Math.Min(2147483000, Math.Ceiling((double)ms))); return UNDEF; }
    static DateTime moment(object t) { double d = (double)t; return EPOCH.AddMilliseconds(Math.Max(-62135596800000, Math.Min(253402214400000, d))); }
    public static object n_tz(object t) { return TimeZoneInfo.Local.GetUtcOffset(moment(t)).TotalMinutes; }
    public static object n_tzName(object t) { TimeZoneInfo z = TimeZoneInfo.Local; return z.IsDaylightSavingTime(moment(t)) ? z.DaylightName : z.StandardName; }

    /* ---- modules ---- */
    public static void start(Code prelude) { call(fn(prelude, "", 0), UNDEF); }
    public static void define(string id, Code load) { call(intrinsics["defineModule"], UNDEF, id, fn(load, "", 5)); }
    public static object require(object id) { return call(intrinsics["require"], UNDEF, id); }
    public static void run(string id) { call(intrinsics["main"], UNDEF, id); }
    /// <summary>Runs the program on a thread with room for deep recursion.</summary>
    public static void guard(Action program) { Thread t = new Thread(() => program(), 1 << 29); t.Start(); t.Join(); }
}
