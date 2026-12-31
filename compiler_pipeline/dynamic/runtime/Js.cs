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
    public static object n_pow(object a, object b) { double x = (double)a, y = (double)b; if (!SYSTEM_MATH) return JsMath.m_pow(x, y); return y != y || (Math.Abs(x) == 1 && double.IsInfinity(y)) ? double.NaN : Math.Pow(x, y); }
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
    // The case of letters by Unicode 16, taken from the tables of Node 22; .NET knows other letters in each version.
    static readonly int[] UPPER = { // first, last, step (0: one letter) and what to add, for each run of letters
        0x61, 0x7a, 1, -0x20, 0xb5, 0xb5, 0, 0x2e7, 0xe0, 0xf6, 1, -0x20, 0xf8, 0xfe, 1, -0x20, 0xff, 0xff, 0, 0x79, 0x101, 0x12f, 2, -1, 0x131, 0x131, 0, -0xe8, 0x133, 0x137,
        2, -1, 0x13a, 0x148, 2, -1, 0x14b, 0x177, 2, -1, 0x17a, 0x17e, 2, -1, 0x17f, 0x17f, 0, -0x12c, 0x180, 0x180, 0, 0xc3, 0x183, 0x185, 2, -1, 0x188, 0x188, 0, -1, 0x18c,
        0x18c, 0, -1, 0x192, 0x192, 0, -1, 0x195, 0x195, 0, 0x61, 0x199, 0x199, 0, -1, 0x19a, 0x19a, 0, 0xa3, 0x19b, 0x19b, 0, 0xa641, 0x19e, 0x19e, 0, 0x82, 0x1a1, 0x1a5, 2,
        -1, 0x1a8, 0x1a8, 0, -1, 0x1ad, 0x1ad, 0, -1, 0x1b0, 0x1b0, 0, -1, 0x1b4, 0x1b6, 2, -1, 0x1b9, 0x1b9, 0, -1, 0x1bd, 0x1bd, 0, -1, 0x1bf, 0x1bf, 0, 0x38, 0x1c5, 0x1c5,
        0, -1, 0x1c6, 0x1c6, 0, -2, 0x1c8, 0x1c8, 0, -1, 0x1c9, 0x1c9, 0, -2, 0x1cb, 0x1cb, 0, -1, 0x1cc, 0x1cc, 0, -2, 0x1ce, 0x1dc, 2, -1, 0x1dd, 0x1dd, 0, -0x4f, 0x1df,
        0x1ef, 2, -1, 0x1f2, 0x1f2, 0, -1, 0x1f3, 0x1f3, 0, -2, 0x1f5, 0x1f5, 0, -1, 0x1f9, 0x21f, 2, -1, 0x223, 0x233, 2, -1, 0x23c, 0x23c, 0, -1, 0x23f, 0x240, 1, 0x2a3f,
        0x242, 0x242, 0, -1, 0x247, 0x24f, 2, -1, 0x250, 0x250, 0, 0x2a1f, 0x251, 0x251, 0, 0x2a1c, 0x252, 0x252, 0, 0x2a1e, 0x253, 0x253, 0, -0xd2, 0x254, 0x254, 0, -0xce,
        0x256, 0x257, 1, -0xcd, 0x259, 0x259, 0, -0xca, 0x25b, 0x25b, 0, -0xcb, 0x25c, 0x25c, 0, 0xa54f, 0x260, 0x260, 0, -0xcd, 0x261, 0x261, 0, 0xa54b, 0x263, 0x263, 0,
        -0xcf, 0x264, 0x264, 0, 0xa567, 0x265, 0x265, 0, 0xa528, 0x266, 0x266, 0, 0xa544, 0x268, 0x268, 0, -0xd1, 0x269, 0x269, 0, -0xd3, 0x26a, 0x26a, 0, 0xa544, 0x26b,
        0x26b, 0, 0x29f7, 0x26c, 0x26c, 0, 0xa541, 0x26f, 0x26f, 0, -0xd3, 0x271, 0x271, 0, 0x29fd, 0x272, 0x272, 0, -0xd5, 0x275, 0x275, 0, -0xd6, 0x27d, 0x27d, 0, 0x29e7,
        0x280, 0x280, 0, -0xda, 0x282, 0x282, 0, 0xa543, 0x283, 0x283, 0, -0xda, 0x287, 0x287, 0, 0xa52a, 0x288, 0x288, 0, -0xda, 0x289, 0x289, 0, -0x45, 0x28a, 0x28b, 1,
        -0xd9, 0x28c, 0x28c, 0, -0x47, 0x292, 0x292, 0, -0xdb, 0x29d, 0x29d, 0, 0xa515, 0x29e, 0x29e, 0, 0xa512, 0x345, 0x345, 0, 0x54, 0x371, 0x373, 2, -1, 0x377, 0x377, 0,
        -1, 0x37b, 0x37d, 1, 0x82, 0x3ac, 0x3ac, 0, -0x26, 0x3ad, 0x3af, 1, -0x25, 0x3b1, 0x3c1, 1, -0x20, 0x3c2, 0x3c2, 0, -0x1f, 0x3c3, 0x3cb, 1, -0x20, 0x3cc, 0x3cc, 0,
        -0x40, 0x3cd, 0x3ce, 1, -0x3f, 0x3d0, 0x3d0, 0, -0x3e, 0x3d1, 0x3d1, 0, -0x39, 0x3d5, 0x3d5, 0, -0x2f, 0x3d6, 0x3d6, 0, -0x36, 0x3d7, 0x3d7, 0, -8, 0x3d9, 0x3ef, 2,
        -1, 0x3f0, 0x3f0, 0, -0x56, 0x3f1, 0x3f1, 0, -0x50, 0x3f2, 0x3f2, 0, 7, 0x3f3, 0x3f3, 0, -0x74, 0x3f5, 0x3f5, 0, -0x60, 0x3f8, 0x3f8, 0, -1, 0x3fb, 0x3fb, 0, -1,
        0x430, 0x44f, 1, -0x20, 0x450, 0x45f, 1, -0x50, 0x461, 0x481, 2, -1, 0x48b, 0x4bf, 2, -1, 0x4c2, 0x4ce, 2, -1, 0x4cf, 0x4cf, 0, -0xf, 0x4d1, 0x52f, 2, -1, 0x561,
        0x586, 1, -0x30, 0x10d0, 0x10fa, 1, 0xbc0, 0x10fd, 0x10ff, 1, 0xbc0, 0x13f8, 0x13fd, 1, -8, 0x1c80, 0x1c80, 0, -0x186e, 0x1c81, 0x1c81, 0, -0x186d, 0x1c82, 0x1c82, 0,
        -0x1864, 0x1c83, 0x1c84, 1, -0x1862, 0x1c85, 0x1c85, 0, -0x1863, 0x1c86, 0x1c86, 0, -0x185c, 0x1c87, 0x1c87, 0, -0x1825, 0x1c88, 0x1c88, 0, 0x89c2, 0x1c8a, 0x1c8a, 0,
        -1, 0x1d79, 0x1d79, 0, 0x8a04, 0x1d7d, 0x1d7d, 0, 0xee6, 0x1d8e, 0x1d8e, 0, 0x8a38, 0x1e01, 0x1e95, 2, -1, 0x1e9b, 0x1e9b, 0, -0x3b, 0x1ea1, 0x1eff, 2, -1, 0x1f00,
        0x1f07, 1, 8, 0x1f10, 0x1f15, 1, 8, 0x1f20, 0x1f27, 1, 8, 0x1f30, 0x1f37, 1, 8, 0x1f40, 0x1f45, 1, 8, 0x1f51, 0x1f57, 2, 8, 0x1f60, 0x1f67, 1, 8, 0x1f70, 0x1f71, 1,
        0x4a, 0x1f72, 0x1f75, 1, 0x56, 0x1f76, 0x1f77, 1, 0x64, 0x1f78, 0x1f79, 1, 0x80, 0x1f7a, 0x1f7b, 1, 0x70, 0x1f7c, 0x1f7d, 1, 0x7e, 0x1fb0, 0x1fb1, 1, 8, 0x1fbe,
        0x1fbe, 0, -0x1c25, 0x1fd0, 0x1fd1, 1, 8, 0x1fe0, 0x1fe1, 1, 8, 0x1fe5, 0x1fe5, 0, 7, 0x214e, 0x214e, 0, -0x1c, 0x2170, 0x217f, 1, -0x10, 0x2184, 0x2184, 0, -1,
        0x24d0, 0x24e9, 1, -0x1a, 0x2c30, 0x2c5f, 1, -0x30, 0x2c61, 0x2c61, 0, -1, 0x2c65, 0x2c65, 0, -0x2a2b, 0x2c66, 0x2c66, 0, -0x2a28, 0x2c68, 0x2c6c, 2, -1, 0x2c73,
        0x2c73, 0, -1, 0x2c76, 0x2c76, 0, -1, 0x2c81, 0x2ce3, 2, -1, 0x2cec, 0x2cee, 2, -1, 0x2cf3, 0x2cf3, 0, -1, 0x2d00, 0x2d25, 1, -0x1c60, 0x2d27, 0x2d27, 0, -0x1c60,
        0x2d2d, 0x2d2d, 0, -0x1c60, 0xa641, 0xa66d, 2, -1, 0xa681, 0xa69b, 2, -1, 0xa723, 0xa72f, 2, -1, 0xa733, 0xa76f, 2, -1, 0xa77a, 0xa77c, 2, -1, 0xa77f, 0xa787, 2, -1,
        0xa78c, 0xa78c, 0, -1, 0xa791, 0xa793, 2, -1, 0xa794, 0xa794, 0, 0x30, 0xa797, 0xa7a9, 2, -1, 0xa7b5, 0xa7c3, 2, -1, 0xa7c8, 0xa7ca, 2, -1, 0xa7cd, 0xa7cd, 0, -1,
        0xa7d1, 0xa7d1, 0, -1, 0xa7d7, 0xa7db, 2, -1, 0xa7f6, 0xa7f6, 0, -1, 0xab53, 0xab53, 0, -0x3a0, 0xab70, 0xabbf, 1, -0x97d0, 0xff41, 0xff5a, 1, -0x20, 0x10428, 0x1044f,
        1, -0x28, 0x104d8, 0x104fb, 1, -0x28, 0x10597, 0x105a1, 1, -0x27, 0x105a3, 0x105b1, 1, -0x27, 0x105b3, 0x105b9, 1, -0x27, 0x105bb, 0x105bc, 1, -0x27, 0x10cc0, 0x10cf2,
        1, -0x40, 0x10d70, 0x10d85, 1, -0x20, 0x118c0, 0x118df, 1, -0x20, 0x16e60, 0x16e7f, 1, -0x20, 0x1e922, 0x1e943, 1, -0x22
    };
    static readonly int[] LOWER = {
        0x41, 0x5a, 1, 0x20, 0xc0, 0xd6, 1, 0x20, 0xd8, 0xde, 1, 0x20, 0x100, 0x12e, 2, 1, 0x132, 0x136, 2, 1, 0x139, 0x147, 2, 1, 0x14a, 0x176, 2, 1, 0x178, 0x178, 0, -0x79,
        0x179, 0x17d, 2, 1, 0x181, 0x181, 0, 0xd2, 0x182, 0x184, 2, 1, 0x186, 0x186, 0, 0xce, 0x187, 0x187, 0, 1, 0x189, 0x18a, 1, 0xcd, 0x18b, 0x18b, 0, 1, 0x18e, 0x18e, 0,
        0x4f, 0x18f, 0x18f, 0, 0xca, 0x190, 0x190, 0, 0xcb, 0x191, 0x191, 0, 1, 0x193, 0x193, 0, 0xcd, 0x194, 0x194, 0, 0xcf, 0x196, 0x196, 0, 0xd3, 0x197, 0x197, 0, 0xd1,
        0x198, 0x198, 0, 1, 0x19c, 0x19c, 0, 0xd3, 0x19d, 0x19d, 0, 0xd5, 0x19f, 0x19f, 0, 0xd6, 0x1a0, 0x1a4, 2, 1, 0x1a6, 0x1a6, 0, 0xda, 0x1a7, 0x1a7, 0, 1, 0x1a9, 0x1a9,
        0, 0xda, 0x1ac, 0x1ac, 0, 1, 0x1ae, 0x1ae, 0, 0xda, 0x1af, 0x1af, 0, 1, 0x1b1, 0x1b2, 1, 0xd9, 0x1b3, 0x1b5, 2, 1, 0x1b7, 0x1b7, 0, 0xdb, 0x1b8, 0x1b8, 0, 1, 0x1bc,
        0x1bc, 0, 1, 0x1c4, 0x1c4, 0, 2, 0x1c5, 0x1c5, 0, 1, 0x1c7, 0x1c7, 0, 2, 0x1c8, 0x1c8, 0, 1, 0x1ca, 0x1ca, 0, 2, 0x1cb, 0x1db, 2, 1, 0x1de, 0x1ee, 2, 1, 0x1f1, 0x1f1,
        0, 2, 0x1f2, 0x1f4, 2, 1, 0x1f6, 0x1f6, 0, -0x61, 0x1f7, 0x1f7, 0, -0x38, 0x1f8, 0x21e, 2, 1, 0x220, 0x220, 0, -0x82, 0x222, 0x232, 2, 1, 0x23a, 0x23a, 0, 0x2a2b,
        0x23b, 0x23b, 0, 1, 0x23d, 0x23d, 0, -0xa3, 0x23e, 0x23e, 0, 0x2a28, 0x241, 0x241, 0, 1, 0x243, 0x243, 0, -0xc3, 0x244, 0x244, 0, 0x45, 0x245, 0x245, 0, 0x47, 0x246,
        0x24e, 2, 1, 0x370, 0x372, 2, 1, 0x376, 0x376, 0, 1, 0x37f, 0x37f, 0, 0x74, 0x386, 0x386, 0, 0x26, 0x388, 0x38a, 1, 0x25, 0x38c, 0x38c, 0, 0x40, 0x38e, 0x38f, 1, 0x3f,
        0x391, 0x3a1, 1, 0x20, 0x3a3, 0x3ab, 1, 0x20, 0x3cf, 0x3cf, 0, 8, 0x3d8, 0x3ee, 2, 1, 0x3f4, 0x3f4, 0, -0x3c, 0x3f7, 0x3f7, 0, 1, 0x3f9, 0x3f9, 0, -7, 0x3fa, 0x3fa, 0,
        1, 0x3fd, 0x3ff, 1, -0x82, 0x400, 0x40f, 1, 0x50, 0x410, 0x42f, 1, 0x20, 0x460, 0x480, 2, 1, 0x48a, 0x4be, 2, 1, 0x4c0, 0x4c0, 0, 0xf, 0x4c1, 0x4cd, 2, 1, 0x4d0,
        0x52e, 2, 1, 0x531, 0x556, 1, 0x30, 0x10a0, 0x10c5, 1, 0x1c60, 0x10c7, 0x10c7, 0, 0x1c60, 0x10cd, 0x10cd, 0, 0x1c60, 0x13a0, 0x13ef, 1, 0x97d0, 0x13f0, 0x13f5, 1, 8,
        0x1c89, 0x1c89, 0, 1, 0x1c90, 0x1cba, 1, -0xbc0, 0x1cbd, 0x1cbf, 1, -0xbc0, 0x1e00, 0x1e94, 2, 1, 0x1e9e, 0x1e9e, 0, -0x1dbf, 0x1ea0, 0x1efe, 2, 1, 0x1f08, 0x1f0f, 1,
        -8, 0x1f18, 0x1f1d, 1, -8, 0x1f28, 0x1f2f, 1, -8, 0x1f38, 0x1f3f, 1, -8, 0x1f48, 0x1f4d, 1, -8, 0x1f59, 0x1f5f, 2, -8, 0x1f68, 0x1f6f, 1, -8, 0x1f88, 0x1f8f, 1, -8,
        0x1f98, 0x1f9f, 1, -8, 0x1fa8, 0x1faf, 1, -8, 0x1fb8, 0x1fb9, 1, -8, 0x1fba, 0x1fbb, 1, -0x4a, 0x1fbc, 0x1fbc, 0, -9, 0x1fc8, 0x1fcb, 1, -0x56, 0x1fcc, 0x1fcc, 0, -9,
        0x1fd8, 0x1fd9, 1, -8, 0x1fda, 0x1fdb, 1, -0x64, 0x1fe8, 0x1fe9, 1, -8, 0x1fea, 0x1feb, 1, -0x70, 0x1fec, 0x1fec, 0, -7, 0x1ff8, 0x1ff9, 1, -0x80, 0x1ffa, 0x1ffb, 1,
        -0x7e, 0x1ffc, 0x1ffc, 0, -9, 0x2126, 0x2126, 0, -0x1d5d, 0x212a, 0x212a, 0, -0x20bf, 0x212b, 0x212b, 0, -0x2046, 0x2132, 0x2132, 0, 0x1c, 0x2160, 0x216f, 1, 0x10,
        0x2183, 0x2183, 0, 1, 0x24b6, 0x24cf, 1, 0x1a, 0x2c00, 0x2c2f, 1, 0x30, 0x2c60, 0x2c60, 0, 1, 0x2c62, 0x2c62, 0, -0x29f7, 0x2c63, 0x2c63, 0, -0xee6, 0x2c64, 0x2c64, 0,
        -0x29e7, 0x2c67, 0x2c6b, 2, 1, 0x2c6d, 0x2c6d, 0, -0x2a1c, 0x2c6e, 0x2c6e, 0, -0x29fd, 0x2c6f, 0x2c6f, 0, -0x2a1f, 0x2c70, 0x2c70, 0, -0x2a1e, 0x2c72, 0x2c72, 0, 1,
        0x2c75, 0x2c75, 0, 1, 0x2c7e, 0x2c7f, 1, -0x2a3f, 0x2c80, 0x2ce2, 2, 1, 0x2ceb, 0x2ced, 2, 1, 0x2cf2, 0x2cf2, 0, 1, 0xa640, 0xa66c, 2, 1, 0xa680, 0xa69a, 2, 1, 0xa722,
        0xa72e, 2, 1, 0xa732, 0xa76e, 2, 1, 0xa779, 0xa77b, 2, 1, 0xa77d, 0xa77d, 0, -0x8a04, 0xa77e, 0xa786, 2, 1, 0xa78b, 0xa78b, 0, 1, 0xa78d, 0xa78d, 0, -0xa528, 0xa790,
        0xa792, 2, 1, 0xa796, 0xa7a8, 2, 1, 0xa7aa, 0xa7aa, 0, -0xa544, 0xa7ab, 0xa7ab, 0, -0xa54f, 0xa7ac, 0xa7ac, 0, -0xa54b, 0xa7ad, 0xa7ad, 0, -0xa541, 0xa7ae, 0xa7ae, 0,
        -0xa544, 0xa7b0, 0xa7b0, 0, -0xa512, 0xa7b1, 0xa7b1, 0, -0xa52a, 0xa7b2, 0xa7b2, 0, -0xa515, 0xa7b3, 0xa7b3, 0, 0x3a0, 0xa7b4, 0xa7c2, 2, 1, 0xa7c4, 0xa7c4, 0, -0x30,
        0xa7c5, 0xa7c5, 0, -0xa543, 0xa7c6, 0xa7c6, 0, -0x8a38, 0xa7c7, 0xa7c9, 2, 1, 0xa7cb, 0xa7cb, 0, -0xa567, 0xa7cc, 0xa7cc, 0, 1, 0xa7d0, 0xa7d0, 0, 1, 0xa7d6, 0xa7da,
        2, 1, 0xa7dc, 0xa7dc, 0, -0xa641, 0xa7f5, 0xa7f5, 0, 1, 0xff21, 0xff3a, 1, 0x20, 0x10400, 0x10427, 1, 0x28, 0x104b0, 0x104d3, 1, 0x28, 0x10570, 0x1057a, 1, 0x27,
        0x1057c, 0x1058a, 1, 0x27, 0x1058c, 0x10592, 1, 0x27, 0x10594, 0x10595, 1, 0x27, 0x10c80, 0x10cb2, 1, 0x40, 0x10d50, 0x10d65, 1, 0x20, 0x118a0, 0x118bf, 1, 0x20,
        0x16e40, 0x16e5f, 1, 0x20, 0x1e900, 0x1e921, 1, 0x22
    };
    static readonly int[] LONG_UPPER = { // a letter and the two or three it becomes
        0xdf, 0x53, 0x53, 0, 0x149, 0x2bc, 0x4e, 0, 0x1f0, 0x4a, 0x30c, 0, 0x390, 0x399, 0x308, 0x301, 0x3b0, 0x3a5, 0x308, 0x301, 0x587, 0x535, 0x552, 0, 0x1e96, 0x48, 0x331,
        0, 0x1e97, 0x54, 0x308, 0, 0x1e98, 0x57, 0x30a, 0, 0x1e99, 0x59, 0x30a, 0, 0x1e9a, 0x41, 0x2be, 0, 0x1f50, 0x3a5, 0x313, 0, 0x1f52, 0x3a5, 0x313, 0x300, 0x1f54, 0x3a5,
        0x313, 0x301, 0x1f56, 0x3a5, 0x313, 0x342, 0x1f80, 0x1f08, 0x399, 0, 0x1f81, 0x1f09, 0x399, 0, 0x1f82, 0x1f0a, 0x399, 0, 0x1f83, 0x1f0b, 0x399, 0, 0x1f84, 0x1f0c,
        0x399, 0, 0x1f85, 0x1f0d, 0x399, 0, 0x1f86, 0x1f0e, 0x399, 0, 0x1f87, 0x1f0f, 0x399, 0, 0x1f88, 0x1f08, 0x399, 0, 0x1f89, 0x1f09, 0x399, 0, 0x1f8a, 0x1f0a, 0x399, 0,
        0x1f8b, 0x1f0b, 0x399, 0, 0x1f8c, 0x1f0c, 0x399, 0, 0x1f8d, 0x1f0d, 0x399, 0, 0x1f8e, 0x1f0e, 0x399, 0, 0x1f8f, 0x1f0f, 0x399, 0, 0x1f90, 0x1f28, 0x399, 0, 0x1f91,
        0x1f29, 0x399, 0, 0x1f92, 0x1f2a, 0x399, 0, 0x1f93, 0x1f2b, 0x399, 0, 0x1f94, 0x1f2c, 0x399, 0, 0x1f95, 0x1f2d, 0x399, 0, 0x1f96, 0x1f2e, 0x399, 0, 0x1f97, 0x1f2f,
        0x399, 0, 0x1f98, 0x1f28, 0x399, 0, 0x1f99, 0x1f29, 0x399, 0, 0x1f9a, 0x1f2a, 0x399, 0, 0x1f9b, 0x1f2b, 0x399, 0, 0x1f9c, 0x1f2c, 0x399, 0, 0x1f9d, 0x1f2d, 0x399, 0,
        0x1f9e, 0x1f2e, 0x399, 0, 0x1f9f, 0x1f2f, 0x399, 0, 0x1fa0, 0x1f68, 0x399, 0, 0x1fa1, 0x1f69, 0x399, 0, 0x1fa2, 0x1f6a, 0x399, 0, 0x1fa3, 0x1f6b, 0x399, 0, 0x1fa4,
        0x1f6c, 0x399, 0, 0x1fa5, 0x1f6d, 0x399, 0, 0x1fa6, 0x1f6e, 0x399, 0, 0x1fa7, 0x1f6f, 0x399, 0, 0x1fa8, 0x1f68, 0x399, 0, 0x1fa9, 0x1f69, 0x399, 0, 0x1faa, 0x1f6a,
        0x399, 0, 0x1fab, 0x1f6b, 0x399, 0, 0x1fac, 0x1f6c, 0x399, 0, 0x1fad, 0x1f6d, 0x399, 0, 0x1fae, 0x1f6e, 0x399, 0, 0x1faf, 0x1f6f, 0x399, 0, 0x1fb2, 0x1fba, 0x399, 0,
        0x1fb3, 0x391, 0x399, 0, 0x1fb4, 0x386, 0x399, 0, 0x1fb6, 0x391, 0x342, 0, 0x1fb7, 0x391, 0x342, 0x399, 0x1fbc, 0x391, 0x399, 0, 0x1fc2, 0x1fca, 0x399, 0, 0x1fc3,
        0x397, 0x399, 0, 0x1fc4, 0x389, 0x399, 0, 0x1fc6, 0x397, 0x342, 0, 0x1fc7, 0x397, 0x342, 0x399, 0x1fcc, 0x397, 0x399, 0, 0x1fd2, 0x399, 0x308, 0x300, 0x1fd3, 0x399,
        0x308, 0x301, 0x1fd6, 0x399, 0x342, 0, 0x1fd7, 0x399, 0x308, 0x342, 0x1fe2, 0x3a5, 0x308, 0x300, 0x1fe3, 0x3a5, 0x308, 0x301, 0x1fe4, 0x3a1, 0x313, 0, 0x1fe6, 0x3a5,
        0x342, 0, 0x1fe7, 0x3a5, 0x308, 0x342, 0x1ff2, 0x1ffa, 0x399, 0, 0x1ff3, 0x3a9, 0x399, 0, 0x1ff4, 0x38f, 0x399, 0, 0x1ff6, 0x3a9, 0x342, 0, 0x1ff7, 0x3a9, 0x342,
        0x399, 0x1ffc, 0x3a9, 0x399, 0, 0xfb00, 0x46, 0x46, 0, 0xfb01, 0x46, 0x49, 0, 0xfb02, 0x46, 0x4c, 0, 0xfb03, 0x46, 0x46, 0x49, 0xfb04, 0x46, 0x46, 0x4c, 0xfb05, 0x53,
        0x54, 0, 0xfb06, 0x53, 0x54, 0, 0xfb13, 0x544, 0x546, 0, 0xfb14, 0x544, 0x535, 0, 0xfb15, 0x544, 0x53b, 0, 0xfb16, 0x54e, 0x546, 0, 0xfb17, 0x544, 0x53d, 0
    };
    static readonly int[] CASED = { // first and last
        0x41, 0x5a, 0x61, 0x7a, 0xaa, 0xaa, 0xb5, 0xb5, 0xba, 0xba, 0xc0, 0xd6, 0xd8, 0xf6, 0xf8, 0x1ba, 0x1bc, 0x1bf, 0x1c4, 0x293, 0x295, 0x2b8, 0x2c0, 0x2c1, 0x2e0, 0x2e4,
        0x345, 0x345, 0x370, 0x373, 0x376, 0x377, 0x37a, 0x37d, 0x37f, 0x37f, 0x386, 0x386, 0x388, 0x38a, 0x38c, 0x38c, 0x38e, 0x3a1, 0x3a3, 0x3f5, 0x3f7, 0x481, 0x48a, 0x52f,
        0x531, 0x556, 0x560, 0x588, 0x10a0, 0x10c5, 0x10c7, 0x10c7, 0x10cd, 0x10cd, 0x10d0, 0x10fa, 0x10fc, 0x10ff, 0x13a0, 0x13f5, 0x13f8, 0x13fd, 0x1c80, 0x1c8a, 0x1c90,
        0x1cba, 0x1cbd, 0x1cbf, 0x1d00, 0x1dbf, 0x1e00, 0x1f15, 0x1f18, 0x1f1d, 0x1f20, 0x1f45, 0x1f48, 0x1f4d, 0x1f50, 0x1f57, 0x1f59, 0x1f59, 0x1f5b, 0x1f5b, 0x1f5d, 0x1f5d,
        0x1f5f, 0x1f7d, 0x1f80, 0x1fb4, 0x1fb6, 0x1fbc, 0x1fbe, 0x1fbe, 0x1fc2, 0x1fc4, 0x1fc6, 0x1fcc, 0x1fd0, 0x1fd3, 0x1fd6, 0x1fdb, 0x1fe0, 0x1fec, 0x1ff2, 0x1ff4, 0x1ff6,
        0x1ffc, 0x2071, 0x2071, 0x207f, 0x207f, 0x2090, 0x209c, 0x2102, 0x2102, 0x2107, 0x2107, 0x210a, 0x2113, 0x2115, 0x2115, 0x2119, 0x211d, 0x2124, 0x2124, 0x2126, 0x2126,
        0x2128, 0x2128, 0x212a, 0x212d, 0x212f, 0x2134, 0x2139, 0x2139, 0x213c, 0x213f, 0x2145, 0x2149, 0x214e, 0x214e, 0x2160, 0x217f, 0x2183, 0x2184, 0x24b6, 0x24e9, 0x2c00,
        0x2ce4, 0x2ceb, 0x2cee, 0x2cf2, 0x2cf3, 0x2d00, 0x2d25, 0x2d27, 0x2d27, 0x2d2d, 0x2d2d, 0xa640, 0xa66d, 0xa680, 0xa69d, 0xa722, 0xa787, 0xa78b, 0xa78e, 0xa790, 0xa7cd,
        0xa7d0, 0xa7d1, 0xa7d3, 0xa7d3, 0xa7d5, 0xa7dc, 0xa7f2, 0xa7f6, 0xa7f8, 0xa7fa, 0xab30, 0xab5a, 0xab5c, 0xab69, 0xab70, 0xabbf, 0xfb00, 0xfb06, 0xfb13, 0xfb17, 0xff21,
        0xff3a, 0xff41, 0xff5a, 0x10400, 0x1044f, 0x104b0, 0x104d3, 0x104d8, 0x104fb, 0x10570, 0x1057a, 0x1057c, 0x1058a, 0x1058c, 0x10592, 0x10594, 0x10595, 0x10597, 0x105a1,
        0x105a3, 0x105b1, 0x105b3, 0x105b9, 0x105bb, 0x105bc, 0x10780, 0x10780, 0x10783, 0x10785, 0x10787, 0x107b0, 0x107b2, 0x107ba, 0x10c80, 0x10cb2, 0x10cc0, 0x10cf2,
        0x10d50, 0x10d65, 0x10d70, 0x10d85, 0x118a0, 0x118df, 0x16e40, 0x16e7f, 0x1d400, 0x1d454, 0x1d456, 0x1d49c, 0x1d49e, 0x1d49f, 0x1d4a2, 0x1d4a2, 0x1d4a5, 0x1d4a6,
        0x1d4a9, 0x1d4ac, 0x1d4ae, 0x1d4b9, 0x1d4bb, 0x1d4bb, 0x1d4bd, 0x1d4c3, 0x1d4c5, 0x1d505, 0x1d507, 0x1d50a, 0x1d50d, 0x1d514, 0x1d516, 0x1d51c, 0x1d51e, 0x1d539,
        0x1d53b, 0x1d53e, 0x1d540, 0x1d544, 0x1d546, 0x1d546, 0x1d54a, 0x1d550, 0x1d552, 0x1d6a5, 0x1d6a8, 0x1d6c0, 0x1d6c2, 0x1d6da, 0x1d6dc, 0x1d6fa, 0x1d6fc, 0x1d714,
        0x1d716, 0x1d734, 0x1d736, 0x1d74e, 0x1d750, 0x1d76e, 0x1d770, 0x1d788, 0x1d78a, 0x1d7a8, 0x1d7aa, 0x1d7c2, 0x1d7c4, 0x1d7cb, 0x1df00, 0x1df09, 0x1df0b, 0x1df1e,
        0x1df25, 0x1df2a, 0x1e030, 0x1e06d, 0x1e900, 0x1e943, 0x1f130, 0x1f149, 0x1f150, 0x1f169, 0x1f170, 0x1f189
    };
    static readonly int[] IGNORED = { // what a final sigma looks past
        0x27, 0x27, 0x2e, 0x2e, 0x3a, 0x3a, 0x5e, 0x5e, 0x60, 0x60, 0xa8, 0xa8, 0xad, 0xad, 0xaf, 0xaf, 0xb4, 0xb4, 0xb7, 0xb8, 0x2b0, 0x36f, 0x374, 0x375, 0x37a, 0x37a,
        0x384, 0x385, 0x387, 0x387, 0x483, 0x489, 0x559, 0x559, 0x55f, 0x55f, 0x591, 0x5bd, 0x5bf, 0x5bf, 0x5c1, 0x5c2, 0x5c4, 0x5c5, 0x5c7, 0x5c7, 0x5f4, 0x5f4, 0x600, 0x605,
        0x610, 0x61a, 0x61c, 0x61c, 0x640, 0x640, 0x64b, 0x65f, 0x670, 0x670, 0x6d6, 0x6dd, 0x6df, 0x6e8, 0x6ea, 0x6ed, 0x70f, 0x70f, 0x711, 0x711, 0x730, 0x74a, 0x7a6, 0x7b0,
        0x7eb, 0x7f5, 0x7fa, 0x7fa, 0x7fd, 0x7fd, 0x816, 0x82d, 0x859, 0x85b, 0x888, 0x888, 0x890, 0x891, 0x897, 0x89f, 0x8c9, 0x902, 0x93a, 0x93a, 0x93c, 0x93c, 0x941, 0x948,
        0x94d, 0x94d, 0x951, 0x957, 0x962, 0x963, 0x971, 0x971, 0x981, 0x981, 0x9bc, 0x9bc, 0x9c1, 0x9c4, 0x9cd, 0x9cd, 0x9e2, 0x9e3, 0x9fe, 0x9fe, 0xa01, 0xa02, 0xa3c, 0xa3c,
        0xa41, 0xa42, 0xa47, 0xa48, 0xa4b, 0xa4d, 0xa51, 0xa51, 0xa70, 0xa71, 0xa75, 0xa75, 0xa81, 0xa82, 0xabc, 0xabc, 0xac1, 0xac5, 0xac7, 0xac8, 0xacd, 0xacd, 0xae2, 0xae3,
        0xafa, 0xaff, 0xb01, 0xb01, 0xb3c, 0xb3c, 0xb3f, 0xb3f, 0xb41, 0xb44, 0xb4d, 0xb4d, 0xb55, 0xb56, 0xb62, 0xb63, 0xb82, 0xb82, 0xbc0, 0xbc0, 0xbcd, 0xbcd, 0xc00, 0xc00,
        0xc04, 0xc04, 0xc3c, 0xc3c, 0xc3e, 0xc40, 0xc46, 0xc48, 0xc4a, 0xc4d, 0xc55, 0xc56, 0xc62, 0xc63, 0xc81, 0xc81, 0xcbc, 0xcbc, 0xcbf, 0xcbf, 0xcc6, 0xcc6, 0xccc, 0xccd,
        0xce2, 0xce3, 0xd00, 0xd01, 0xd3b, 0xd3c, 0xd41, 0xd44, 0xd4d, 0xd4d, 0xd62, 0xd63, 0xd81, 0xd81, 0xdca, 0xdca, 0xdd2, 0xdd4, 0xdd6, 0xdd6, 0xe31, 0xe31, 0xe34, 0xe3a,
        0xe46, 0xe4e, 0xeb1, 0xeb1, 0xeb4, 0xebc, 0xec6, 0xec6, 0xec8, 0xece, 0xf18, 0xf19, 0xf35, 0xf35, 0xf37, 0xf37, 0xf39, 0xf39, 0xf71, 0xf7e, 0xf80, 0xf84, 0xf86, 0xf87,
        0xf8d, 0xf97, 0xf99, 0xfbc, 0xfc6, 0xfc6, 0x102d, 0x1030, 0x1032, 0x1037, 0x1039, 0x103a, 0x103d, 0x103e, 0x1058, 0x1059, 0x105e, 0x1060, 0x1071, 0x1074, 0x1082,
        0x1082, 0x1085, 0x1086, 0x108d, 0x108d, 0x109d, 0x109d, 0x10fc, 0x10fc, 0x135d, 0x135f, 0x1712, 0x1714, 0x1732, 0x1733, 0x1752, 0x1753, 0x1772, 0x1773, 0x17b4, 0x17b5,
        0x17b7, 0x17bd, 0x17c6, 0x17c6, 0x17c9, 0x17d3, 0x17d7, 0x17d7, 0x17dd, 0x17dd, 0x180b, 0x180f, 0x1843, 0x1843, 0x1885, 0x1886, 0x18a9, 0x18a9, 0x1920, 0x1922, 0x1927,
        0x1928, 0x1932, 0x1932, 0x1939, 0x193b, 0x1a17, 0x1a18, 0x1a1b, 0x1a1b, 0x1a56, 0x1a56, 0x1a58, 0x1a5e, 0x1a60, 0x1a60, 0x1a62, 0x1a62, 0x1a65, 0x1a6c, 0x1a73, 0x1a7c,
        0x1a7f, 0x1a7f, 0x1aa7, 0x1aa7, 0x1ab0, 0x1ace, 0x1b00, 0x1b03, 0x1b34, 0x1b34, 0x1b36, 0x1b3a, 0x1b3c, 0x1b3c, 0x1b42, 0x1b42, 0x1b6b, 0x1b73, 0x1b80, 0x1b81, 0x1ba2,
        0x1ba5, 0x1ba8, 0x1ba9, 0x1bab, 0x1bad, 0x1be6, 0x1be6, 0x1be8, 0x1be9, 0x1bed, 0x1bed, 0x1bef, 0x1bf1, 0x1c2c, 0x1c33, 0x1c36, 0x1c37, 0x1c78, 0x1c7d, 0x1cd0, 0x1cd2,
        0x1cd4, 0x1ce0, 0x1ce2, 0x1ce8, 0x1ced, 0x1ced, 0x1cf4, 0x1cf4, 0x1cf8, 0x1cf9, 0x1d2c, 0x1d6a, 0x1d78, 0x1d78, 0x1d9b, 0x1dff, 0x1fbd, 0x1fbd, 0x1fbf, 0x1fc1, 0x1fcd,
        0x1fcf, 0x1fdd, 0x1fdf, 0x1fed, 0x1fef, 0x1ffd, 0x1ffe, 0x200b, 0x200f, 0x2018, 0x2019, 0x2024, 0x2024, 0x2027, 0x2027, 0x202a, 0x202e, 0x2060, 0x2064, 0x2066, 0x206f,
        0x2071, 0x2071, 0x207f, 0x207f, 0x2090, 0x209c, 0x20d0, 0x20f0, 0x2c7c, 0x2c7d, 0x2cef, 0x2cf1, 0x2d6f, 0x2d6f, 0x2d7f, 0x2d7f, 0x2de0, 0x2dff, 0x2e2f, 0x2e2f, 0x3005,
        0x3005, 0x302a, 0x302d, 0x3031, 0x3035, 0x303b, 0x303b, 0x3099, 0x309e, 0x30fc, 0x30fe, 0xa015, 0xa015, 0xa4f8, 0xa4fd, 0xa60c, 0xa60c, 0xa66f, 0xa672, 0xa674, 0xa67d,
        0xa67f, 0xa67f, 0xa69c, 0xa69f, 0xa6f0, 0xa6f1, 0xa700, 0xa721, 0xa770, 0xa770, 0xa788, 0xa78a, 0xa7f2, 0xa7f4, 0xa7f8, 0xa7f9, 0xa802, 0xa802, 0xa806, 0xa806, 0xa80b,
        0xa80b, 0xa825, 0xa826, 0xa82c, 0xa82c, 0xa8c4, 0xa8c5, 0xa8e0, 0xa8f1, 0xa8ff, 0xa8ff, 0xa926, 0xa92d, 0xa947, 0xa951, 0xa980, 0xa982, 0xa9b3, 0xa9b3, 0xa9b6, 0xa9b9,
        0xa9bc, 0xa9bd, 0xa9cf, 0xa9cf, 0xa9e5, 0xa9e6, 0xaa29, 0xaa2e, 0xaa31, 0xaa32, 0xaa35, 0xaa36, 0xaa43, 0xaa43, 0xaa4c, 0xaa4c, 0xaa70, 0xaa70, 0xaa7c, 0xaa7c, 0xaab0,
        0xaab0, 0xaab2, 0xaab4, 0xaab7, 0xaab8, 0xaabe, 0xaabf, 0xaac1, 0xaac1, 0xaadd, 0xaadd, 0xaaec, 0xaaed, 0xaaf3, 0xaaf4, 0xaaf6, 0xaaf6, 0xab5b, 0xab5f, 0xab69, 0xab6b,
        0xabe5, 0xabe5, 0xabe8, 0xabe8, 0xabed, 0xabed, 0xfb1e, 0xfb1e, 0xfbb2, 0xfbc2, 0xfe00, 0xfe0f, 0xfe13, 0xfe13, 0xfe20, 0xfe2f, 0xfe52, 0xfe52, 0xfe55, 0xfe55, 0xfeff,
        0xfeff, 0xff07, 0xff07, 0xff0e, 0xff0e, 0xff1a, 0xff1a, 0xff3e, 0xff3e, 0xff40, 0xff40, 0xff70, 0xff70, 0xff9e, 0xff9f, 0xffe3, 0xffe3, 0xfff9, 0xfffb, 0x101fd,
        0x101fd, 0x102e0, 0x102e0, 0x10376, 0x1037a, 0x10780, 0x10785, 0x10787, 0x107b0, 0x107b2, 0x107ba, 0x10a01, 0x10a03, 0x10a05, 0x10a06, 0x10a0c, 0x10a0f, 0x10a38,
        0x10a3a, 0x10a3f, 0x10a3f, 0x10ae5, 0x10ae6, 0x10d24, 0x10d27, 0x10d4e, 0x10d4e, 0x10d69, 0x10d6d, 0x10d6f, 0x10d6f, 0x10eab, 0x10eac, 0x10efc, 0x10eff, 0x10f46,
        0x10f50, 0x10f82, 0x10f85, 0x11001, 0x11001, 0x11038, 0x11046, 0x11070, 0x11070, 0x11073, 0x11074, 0x1107f, 0x11081, 0x110b3, 0x110b6, 0x110b9, 0x110ba, 0x110bd,
        0x110bd, 0x110c2, 0x110c2, 0x110cd, 0x110cd, 0x11100, 0x11102, 0x11127, 0x1112b, 0x1112d, 0x11134, 0x11173, 0x11173, 0x11180, 0x11181, 0x111b6, 0x111be, 0x111c9,
        0x111cc, 0x111cf, 0x111cf, 0x1122f, 0x11231, 0x11234, 0x11234, 0x11236, 0x11237, 0x1123e, 0x1123e, 0x11241, 0x11241, 0x112df, 0x112df, 0x112e3, 0x112ea, 0x11300,
        0x11301, 0x1133b, 0x1133c, 0x11340, 0x11340, 0x11366, 0x1136c, 0x11370, 0x11374, 0x113bb, 0x113c0, 0x113ce, 0x113ce, 0x113d0, 0x113d0, 0x113d2, 0x113d2, 0x113e1,
        0x113e2, 0x11438, 0x1143f, 0x11442, 0x11444, 0x11446, 0x11446, 0x1145e, 0x1145e, 0x114b3, 0x114b8, 0x114ba, 0x114ba, 0x114bf, 0x114c0, 0x114c2, 0x114c3, 0x115b2,
        0x115b5, 0x115bc, 0x115bd, 0x115bf, 0x115c0, 0x115dc, 0x115dd, 0x11633, 0x1163a, 0x1163d, 0x1163d, 0x1163f, 0x11640, 0x116ab, 0x116ab, 0x116ad, 0x116ad, 0x116b0,
        0x116b5, 0x116b7, 0x116b7, 0x1171d, 0x1171d, 0x1171f, 0x1171f, 0x11722, 0x11725, 0x11727, 0x1172b, 0x1182f, 0x11837, 0x11839, 0x1183a, 0x1193b, 0x1193c, 0x1193e,
        0x1193e, 0x11943, 0x11943, 0x119d4, 0x119d7, 0x119da, 0x119db, 0x119e0, 0x119e0, 0x11a01, 0x11a0a, 0x11a33, 0x11a38, 0x11a3b, 0x11a3e, 0x11a47, 0x11a47, 0x11a51,
        0x11a56, 0x11a59, 0x11a5b, 0x11a8a, 0x11a96, 0x11a98, 0x11a99, 0x11c30, 0x11c36, 0x11c38, 0x11c3d, 0x11c3f, 0x11c3f, 0x11c92, 0x11ca7, 0x11caa, 0x11cb0, 0x11cb2,
        0x11cb3, 0x11cb5, 0x11cb6, 0x11d31, 0x11d36, 0x11d3a, 0x11d3a, 0x11d3c, 0x11d3d, 0x11d3f, 0x11d45, 0x11d47, 0x11d47, 0x11d90, 0x11d91, 0x11d95, 0x11d95, 0x11d97,
        0x11d97, 0x11ef3, 0x11ef4, 0x11f00, 0x11f01, 0x11f36, 0x11f3a, 0x11f40, 0x11f40, 0x11f42, 0x11f42, 0x11f5a, 0x11f5a, 0x13430, 0x13440, 0x13447, 0x13455, 0x1611e,
        0x16129, 0x1612d, 0x1612f, 0x16af0, 0x16af4, 0x16b30, 0x16b36, 0x16b40, 0x16b43, 0x16d40, 0x16d42, 0x16d6b, 0x16d6c, 0x16f4f, 0x16f4f, 0x16f8f, 0x16f9f, 0x16fe0,
        0x16fe1, 0x16fe3, 0x16fe4, 0x1aff0, 0x1aff3, 0x1aff5, 0x1affb, 0x1affd, 0x1affe, 0x1bc9d, 0x1bc9e, 0x1bca0, 0x1bca3, 0x1cf00, 0x1cf2d, 0x1cf30, 0x1cf46, 0x1d167,
        0x1d169, 0x1d173, 0x1d182, 0x1d185, 0x1d18b, 0x1d1aa, 0x1d1ad, 0x1d242, 0x1d244, 0x1da00, 0x1da36, 0x1da3b, 0x1da6c, 0x1da75, 0x1da75, 0x1da84, 0x1da84, 0x1da9b,
        0x1da9f, 0x1daa1, 0x1daaf, 0x1e000, 0x1e006, 0x1e008, 0x1e018, 0x1e01b, 0x1e021, 0x1e023, 0x1e024, 0x1e026, 0x1e02a, 0x1e030, 0x1e06d, 0x1e08f, 0x1e08f, 0x1e130,
        0x1e13d, 0x1e2ae, 0x1e2ae, 0x1e2ec, 0x1e2ef, 0x1e4eb, 0x1e4ef, 0x1e5ee, 0x1e5ef, 0x1e8d0, 0x1e8d6, 0x1e944, 0x1e94b, 0x1f3fb, 0x1f3ff, 0xe0001, 0xe0001, 0xe0020,
        0xe007f, 0xe0100, 0xe01ef
    };
    static int runOf(int[] t, int width, int c) {
        int a = 0, b = t.Length / width - 1;
        while (a <= b) { int m = (a + b) / 2; if (c < t[m * width]) b = m - 1; else if (c > t[m * width + 1]) a = m + 1; else return m * width; }
        return -1;
    }
    static int fold(int c, bool up) {
        int[] t = up ? UPPER : LOWER; int i = runOf(t, 4, c);
        return i < 0 || (t[i + 2] != 0 && (c - t[i]) % t[i + 2] != 0) ? c : c + t[i + 3];
    }
    static int pointAt(string s, int i) { return char.IsHighSurrogate(s[i]) && i + 1 < s.Length && char.IsLowSurrogate(s[i + 1]) ? char.ConvertToUtf32(s[i], s[i + 1]) : s[i]; }
    static int pointBefore(string s, int i) { return i > 1 && char.IsLowSurrogate(s[i - 1]) && char.IsHighSurrogate(s[i - 2]) ? pointAt(s, i - 2) : s[i - 1]; }
    /// <summary>A capital sigma that ends a word becomes another letter.</summary>
    static char smallSigma(string s, int i) {
        int a = i, b = i + 1, c;
        while (a > 0 && runOf(IGNORED, 2, c = pointBefore(s, a)) >= 0) a -= c > 0xffff ? 2 : 1;
        while (b < s.Length && runOf(IGNORED, 2, c = pointAt(s, b)) >= 0) b += c > 0xffff ? 2 : 1;
        return a > 0 && runOf(CASED, 2, pointBefore(s, a)) >= 0 && !(b < s.Length && runOf(CASED, 2, pointAt(s, b)) >= 0) ? '\u03c2' : '\u03c3';
    }
    static string changeCase(string s, bool up) {
        int i = 0; while (i < s.Length && s[i] < 128) i++;
        if (i == s.Length) return up ? s.ToUpperInvariant() : s.ToLowerInvariant();
        StringBuilder r = new StringBuilder(s.Length + 8);
        for (i = 0; i < s.Length; i++) {
            int c = pointAt(s, i), j = 0;
            if (c > 0xffff) { r.Append(char.ConvertFromUtf32(fold(c, up))); i++; continue; }
            if (!up && c == 0x130) { r.Append("i\u0307"); continue; }
            if (up && c >= 0xdf) { while (j < LONG_UPPER.Length && LONG_UPPER[j] < c) j += 4; if (j < LONG_UPPER.Length && LONG_UPPER[j] == c) { for (c = 1; c < 4 && LONG_UPPER[j + c] != 0; c++) r.Append((char)LONG_UPPER[j + c]); continue; } }
            r.Append(!up && c == 0x3a3 ? smallSigma(s, i) : (char)fold(c, up));
        }
        return r.ToString();
    }
    public static object n_lower(object s) { return changeCase((string)s, false); }
    public static object n_upper(object s) { return changeCase((string)s, true); }
    public static object n_norm(object s, object f) { string g = (string)f; return ((string)s).Normalize(g == "NFC" ? NormalizationForm.FormC : g == "NFD" ? NormalizationForm.FormD : g == "NFKC" ? NormalizationForm.FormKC : NormalizationForm.FormKD); }
    public static object n_join(object v, object sep) { Arr a = (Arr)v; StringBuilder b = new StringBuilder(); for (int i = 0; i < a.n; i++) { if (i > 0) b.Append((string)sep); b.Append((string)a.a[i]); } return b.ToString(); }
    public static object n_exact(object v) { // the number with 60 decimals, rounded half to even
        double x = (double)v; long bits = BitConverter.DoubleToInt64Bits(x); int e = (int)(bits >> 52 & 2047); BigInteger m = bits & 0xfffffffffffffL; if (e == 0) e++; else m += 1L << 52; e -= 1075;
        m *= BigInteger.Pow(10, 60); if (e >= 0) m <<= e; else { BigInteger r, d = BigInteger.One << -e; m = BigInteger.DivRem(m, d, out r); int c = (r * 2).CompareTo(d); if (c > 0 || (c == 0 && !m.IsEven)) m += 1; }
        string s = m.ToString(CultureInfo.InvariantCulture).PadLeft(61, '0'); return s.Substring(0, s.Length - 60) + "." + s.Substring(s.Length - 60);
    }
    /// <summary>V8 computes these alike on every system; a Python program gets those of the C library, as CPython does.</summary>
    static readonly bool SYSTEM_MATH = false;
    static double v8Math(int id, double x) {
        switch (id) { case 3: return JsMath.m_cbrt(x); case 4: return JsMath.m_sin(x); case 5: return JsMath.m_cos(x); case 6: return JsMath.m_tan(x); case 7: return JsMath.m_asin(x); case 8: return JsMath.m_acos(x); case 9: return JsMath.m_atan(x); case 10: return JsMath.m_sinh(x); case 11: return JsMath.m_cosh(x); case 12: return JsMath.m_tanh(x); case 13: return JsMath.m_asinh(x); case 14: return JsMath.m_acosh(x); case 15: return JsMath.m_atanh(x); case 16: return JsMath.m_exp(x); case 17: return JsMath.m_expm1(x); case 18: return JsMath.m_log(x); case 19: return JsMath.m_log2(x); case 20: return JsMath.m_log10(x); case 21: return JsMath.m_log1p(x); default: return x; }
    }
    public static object n_math(object id, object v) {
        double x = (double)v; int k = (int)(double)id;
        if (k > 2 && k < 22 && (!SYSTEM_MATH || k == 17 || k == 21)) return v8Math(k, x); // .NET has no expm1 and log1p
        switch ((int)(double)id) {
            case 0: return Math.Floor(x); case 1: return Math.Ceiling(x); case 2: return Math.Sqrt(x); case 3: return Math.Cbrt(x); case 4: return Math.Sin(x); case 5: return Math.Cos(x); case 6: return Math.Tan(x); case 7: return Math.Asin(x); case 8: return Math.Acos(x); case 9: return Math.Atan(x); case 10: return Math.Sinh(x); case 11: return Math.Cosh(x); case 12: return Math.Tanh(x); case 13: return Math.Asinh(x); case 14: return Math.Acosh(x); case 15: return Math.Atanh(x);
            case 16: return Math.Exp(x); case 18: return Math.Log(x); case 19: return Math.Log2(x); case 20: return Math.Log10(x); default: return (double)(float)x;
        }
    }
    public static object n_atan2(object a, object b) { return SYSTEM_MATH ? Math.Atan2((double)a, (double)b) : JsMath.m_atan2((double)a, (double)b); }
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
