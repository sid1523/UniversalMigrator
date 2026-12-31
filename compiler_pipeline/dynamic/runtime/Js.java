import java.math.BigDecimal;
import java.math.BigInteger;
import java.math.MathContext;
import java.math.RoundingMode;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** JavaScript values and operators. A value is UNDEF, NULL, Boolean, Double, String, BigInteger, Sym or Obj. */
final class Js {
    private Js() {}

    /** Always true; it keeps javac from calling the code behind a jump unreachable. */
    static boolean T = true;
    static String[] argv = {};

    static final Object UNDEF = new Object() { @Override public String toString() { return "undefined"; } };
    static final Object NULL = new Object() { @Override public String toString() { return "null"; } };
    static final Object HOLE = new Object();
    private static final Object[] NONE = {};
    private static final java.util.Set<String> UNMAPPED = new java.util.HashSet<>(Arrays.asList("@UNMAPPED@".split(" ")));

    interface Code { Object run(Fn fn, Object self, Object[] args); }

    static final class Sym {
        final Object text;
        Sym(Object text) { this.text = text; }
    }

    /** A property with an accessor or with other than the usual attributes. */
    static final class Prop {
        Object value; Object get, set; int flags;
        Prop(Object value, int flags) { this.value = value; this.flags = flags; }
    }

    static class Obj {
        Obj proto; Map<Object, Object> props; String cls = "Object"; Object slot = UNDEF; boolean fixed;
        Obj(Obj proto) { this.proto = proto; }
        Object own(Object k) { return props == null ? null : props.get(k); }
        void put(Object k, Object v) { if (props == null) props = new LinkedHashMap<>(8); props.put(k, v); }
        boolean remove(Object k) { return props != null && props.remove(k) != null; }
    }
    static final class Arr extends Obj {
        Object[] a; int n; int elt; boolean lengthFixed;
        Arr(Object[] a, int n) { super(arrayProto); this.a = a; this.n = n; cls = "Array"; }
        void add(Object v) { if (n == a.length) a = Arrays.copyOf(a, n < 4 ? 8 : n * 2); a[n++] = v; }
        void resize(int m) {
            if (m > a.length) a = Arrays.copyOf(a, Math.max(m, Math.min(a.length * 2, m + 1000)));
            if (m > n) Arrays.fill(a, n, m, HOLE); else Arrays.fill(a, m, n, null);
            n = m;
        }
    }
    static final class Fn extends Obj {
        final Code code; final Object[][] env;
        Fn(Code code, Object[][] env) { super(functionProto); this.code = code; this.env = env; cls = "Function"; }
        @Override Object own(Object k) {
            Object r = super.own(k);
            if (r == null && !fixedPrototype && "prototype".equals(k)) {
                fixedPrototype = true;
                Obj p = new Obj(objectProto);
                p.put("constructor", new Prop(this, 5));
                put("prototype", r = new Prop(p, 1));
            }
            return r;
        }
        boolean fixedPrototype;
    }
    static final class Proxy extends Obj { final boolean callable; Proxy(boolean c) { super(null); callable = c; cls = c ? "Function" : "Object"; } }
    /** Stands for a module or global that the output does not have. */
    static final class Missing extends Obj { final String name; Missing(String name) { super(null); this.name = name; } }

    static final class Throw extends RuntimeException {
        final Object value;
        Throw(Object value) { super(null, null, false, false); this.value = value; }
        @Override public String getMessage() { return value instanceof Obj ? "" + get(value, "stack") : String.valueOf(value); }
    }

    static final Obj objectProto = new Obj(null);
    static final Fn functionProto = new Fn((f, s, a) -> UNDEF, new Object[0][]);
    static final Arr arrayProto = new Arr(new Object[0], 0);
    static { functionProto.proto = objectProto; functionProto.fixedPrototype = true; arrayProto.proto = objectProto; }
    static final Obj globalObject = new Obj(objectProto);
    private static final Map<String, Object> intrinsics = new HashMap<>();
    private static Obj stringProto, numberProto, booleanProto, symbolProto, bigintProto;
    private static Object toPrimitive, hasInstance;

    static Object trap(Object what) {
        flush();
        System.err.println("umig trap: " + what + " has no counterpart in this program");
        System.err.flush();
        Runtime.getRuntime().halt(70);
        return UNDEF;
    }
    static Throw error(String type, String message) { return new Throw(call(intrinsics.get("error"), UNDEF, type, message)); }
    static Throw raise(Object v) { return new Throw(v); }
    static Object caught(Throwable t) {
        if (t instanceof Throw) return ((Throw) t).value;
        if (t instanceof StackOverflowError) return error("RangeError", "Maximum call stack size exceeded").value;
        if (t instanceof RuntimeException) throw (RuntimeException) t;
        throw (Error) t;
    }

    /* ---- values ---- */
    static Object fn(Code code, String name, int length, Object[]... env) {
        Fn f = new Fn(code, env);
        f.put("length", new Prop((double) length, 4));
        f.put("name", new Prop(name, 4));
        return f;
    }
    static Object obj() { return new Obj(objectProto); }
    static Object arr(Object... items) { return new Arr(items, items.length); }
    static Object arguments(Object[] args) { Arr a = new Arr(args.clone(), args.length); Obj o = new Obj(objectProto); for (int i = 0; i < a.n; i++) o.put(Integer.toString(i), a.a[i]); o.put("length", new Prop((double) a.n, 5)); o.put(symIterator(), new Prop(intrinsics.get("argumentsIterator"), 5)); o.cls = "Arguments"; return o; }
    private static Object symIterator() { return intrinsics.get("@iterator"); }
    static Object arg(Object[] a, int i) { return i < a.length ? a[i] : UNDEF; }
    static Object sloppy(Object self) { return self == UNDEF || self == NULL ? globalObject : n_box(self); }
    static void drop(Object v) {}
    static String cat(String... parts) { return String.join("", parts); }
    static Object push(Object arr, Object v) { ((Arr) arr).add(v); return UNDEF; }
    static Object missing(Object name) { return new Missing((String) name); }
    static Object bigint(Object s) { return new BigInteger((String) s); }
    static Object regex(Object source, Object flags) { return call(intrinsics.get("regexp"), UNDEF, source, flags); }
    static Object n_box(Object v) {
        if (v instanceof Obj) return v;
        if (v == UNDEF || v == NULL) return new Obj(objectProto);
        Obj o = new Obj(protoOf(v)); o.slot = v;
        o.cls = v instanceof String ? "String" : v instanceof Double ? "Number" : v instanceof Boolean ? "Boolean" : v instanceof Sym ? "Symbol" : "BigInt";
        if (v instanceof String) { String s = (String) v; for (int i = 0; i < s.length(); i++) o.put(Integer.toString(i), new Prop(s.substring(i, i + 1), 2)); o.put("length", new Prop((double) s.length(), 0)); }
        return o;
    }
    private static Obj protoOf(Object v) { return v instanceof String ? stringProto : v instanceof Double ? numberProto : v instanceof Boolean ? booleanProto : v instanceof Sym ? symbolProto : bigintProto; }

    static boolean truthy(Object v) {
        if (v instanceof Boolean) return (Boolean) v;
        if (v == UNDEF || v == NULL) return false;
        if (v instanceof Double) { double d = (Double) v; return d == d && d != 0; }
        if (v instanceof String) return !((String) v).isEmpty();
        if (v instanceof BigInteger) return ((BigInteger) v).signum() != 0;
        if (v instanceof Missing) trap(((Missing) v).name);
        return true;
    }
    static boolean not(Object v) { return !truthy(v); }
    static boolean nullish(Object v) { return v == UNDEF || v == NULL; }
    static boolean isUndef(Object v) { return v == UNDEF; }
    static boolean upto(Object at, int i) { return (Double) at <= i; }
    static Object typeof(Object v) {
        if (v instanceof String) return "string";
        if (v instanceof Double) return "number";
        if (v instanceof Boolean) return "boolean";
        if (v == UNDEF) return "undefined";
        if (v == NULL) return "object";
        if (v instanceof Fn) return "function";
        if (v instanceof Missing) return trap(((Missing) v).name);
        if (v instanceof Proxy) return ((Proxy) v).callable ? "function" : "object";
        return v instanceof Sym ? "symbol" : v instanceof BigInteger ? "bigint" : "object";
    }

    static Object n_prim(Object v, Object hint) {
        if (!(v instanceof Obj)) return v;
        if (v instanceof Missing) trap(((Missing) v).name);
        Object f = get(v, toPrimitive);
        if (f != UNDEF && f != NULL) { Object r = call(f, v, hint); if (r instanceof Obj) throw error("TypeError", "Cannot convert object to primitive value"); return r; }
        String[] order = "string".equals(hint) ? new String[] {"toString", "valueOf"} : new String[] {"valueOf", "toString"};
        for (String m : order) { f = get(v, m); if (f instanceof Fn || f instanceof Proxy) { Object r = call(f, v); if (!(r instanceof Obj)) return r; } }
        throw error("TypeError", "Cannot convert object to primitive value");
    }
    static double toNum(Object v) {
        if (v instanceof Double) return (Double) v;
        if (v instanceof String) return parse((String) v);
        if (v instanceof Boolean) return (Boolean) v ? 1 : 0;
        if (v == UNDEF) return Double.NaN;
        if (v == NULL) return 0;
        if (v instanceof Sym) throw error("TypeError", "Cannot convert a Symbol value to a number");
        if (v instanceof BigInteger) throw error("TypeError", "Cannot convert a BigInt value to a number");
        return toNum(n_prim(v, "number"));
    }
    static boolean isSpace(char c) { return c == ' ' || (c >= 9 && c <= 13) || c == 0xa0 || c == 0xfeff || c == 0x1680 || (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f || c == 0x3000; }
    static double parse(String s) {
        int a = 0, b = s.length();
        while (a < b && isSpace(s.charAt(a))) a++;
        while (b > a && isSpace(s.charAt(b - 1))) b--;
        if (a == b) return 0;
        s = s.substring(a, b);
        if (s.length() > 2 && s.charAt(0) == '0') {
            char c = Character.toLowerCase(s.charAt(1));
            int r = c == 'x' ? 16 : c == 'o' ? 8 : c == 'b' ? 2 : 0;
            if (r != 0) { for (int i = 2; i < s.length(); i++) if (s.charAt(i) > 127 || Character.digit(s.charAt(i), r) < 0) return Double.NaN; return new BigInteger(s.substring(2), r).doubleValue(); }
        }
        if (s.equals("Infinity") || s.equals("+Infinity")) return Double.POSITIVE_INFINITY;
        if (s.equals("-Infinity")) return Double.NEGATIVE_INFINITY;
        for (int i = 0; i < s.length(); i++) { char c = s.charAt(i); if (!((c >= '0' && c <= '9') || c == '.' || c == 'e' || c == 'E' || c == '+' || c == '-')) return Double.NaN; }
        try { return Double.parseDouble(s); } catch (NumberFormatException e) { return Double.NaN; }
    }
    static String numText(double d) {
        if (d == (long) d && Math.abs(d) < 1e15) return Long.toString((long) d);
        if (d != d) return "NaN";
        if (Double.isInfinite(d)) return d > 0 ? "Infinity" : "-Infinity";
        String neg = d < 0 ? "-" : ""; d = Math.abs(d);
        BigDecimal exact = new BigDecimal(d), r = exact;
        for (int p = 1; p <= 17; p++) { r = exact.round(new MathContext(p, RoundingMode.HALF_EVEN)); if (r.doubleValue() == d) break; }
        r = r.stripTrailingZeros();
        String digits = r.unscaledValue().toString(); int k = digits.length(), n = k - r.scale();
        if (k <= n && n <= 21) return neg + digits + "0".repeat(n - k);
        if (0 < n && n <= 21) return neg + digits.substring(0, n) + "." + digits.substring(n);
        if (-6 < n && n <= 0) return neg + "0." + "0".repeat(-n) + digits;
        int e = n - 1;
        return neg + digits.charAt(0) + (k > 1 ? "." + digits.substring(1) : "") + "e" + (e < 0 ? "-" : "+") + Math.abs(e);
    }
    static String str(Object v) {
        if (v instanceof String) return (String) v;
        if (v instanceof Double) return numText((Double) v);
        if (v instanceof Boolean || v instanceof BigInteger || v == UNDEF || v == NULL) return v.toString();
        if (v instanceof Sym) throw error("TypeError", "Cannot convert a Symbol value to a string");
        return str(n_prim(v, "string"));
    }
    static Object propkey(Object k) {
        if (k instanceof String || k instanceof Sym) return k;
        if (k instanceof Obj) return propkey(n_prim(k, "string"));
        return str(k);
    }

    /* ---- operators ---- */
    static Object add(Object a, Object b) {
        if (a instanceof Double && b instanceof Double) return (Double) a + (Double) b;
        if (a instanceof String && b instanceof String) return ((String) a).concat((String) b);
        a = n_prim(a, "default"); b = n_prim(b, "default");
        if (a instanceof String || b instanceof String) return str(a).concat(str(b));
        if (a instanceof BigInteger && b instanceof BigInteger) return ((BigInteger) a).add((BigInteger) b);
        mixed(a, b);
        return toNum(a) + toNum(b);
    }
    private static void mixed(Object a, Object b) { if (a instanceof BigInteger || b instanceof BigInteger) throw error("TypeError", "Cannot mix BigInt and other types, use explicit conversions"); }
    private static Object numeric(Object v) { v = n_prim(v, "number"); return v instanceof BigInteger ? v : (Object) toNum(v); }
    private static Object arith(int op, Object a, Object b) {
        a = numeric(a); b = numeric(b);
        if (a instanceof BigInteger && b instanceof BigInteger) {
            BigInteger x = (BigInteger) a, y = (BigInteger) b;
            if ((op == 2 || op == 3) && y.signum() == 0) throw error("RangeError", "Division by zero");
            switch (op) {
                case 0: return x.subtract(y); case 1: return x.multiply(y); case 2: return x.divide(y); case 3: return x.remainder(y);
                case 4: if (y.signum() < 0) throw error("RangeError", "Exponent must be non-negative"); return x.pow(y.intValueExact());
                case 5: return x.and(y); case 6: return x.or(y); case 7: return x.xor(y); case 8: return x.shiftLeft(y.intValueExact()); case 9: return x.shiftRight(y.intValueExact());
                default: throw error("TypeError", "BigInts have no unsigned right shift, use >> instead");
            }
        }
        mixed(a, b);
        double x = (Double) a, y = (Double) b;
        switch (op) {
            case 0: return x - y; case 1: return x * y; case 2: return x / y; case 3: return x % y; case 4: return n_pow(x, y);
            case 5: return (double) (int32(x) & int32(y)); case 6: return (double) (int32(x) | int32(y)); case 7: return (double) (int32(x) ^ int32(y));
            case 8: return (double) (int32(x) << (int32(y) & 31)); case 9: return (double) (int32(x) >> (int32(y) & 31)); default: return (double) ((int32(x) & 0xffffffffL) >>> (int32(y) & 31));
        }
    }
    static int int32(double d) {
        int i = (int) d;
        if (i == d) return i;
        if (d != d || Double.isInfinite(d)) return 0;
        if (Math.abs(d) < 9e18) return (int) (long) d;
        return new BigDecimal(d).toBigInteger().intValue();
    }
    static Object sub(Object a, Object b) { return a instanceof Double && b instanceof Double ? (Object) ((Double) a - (Double) b) : arith(0, a, b); }
    static Object mul(Object a, Object b) { return a instanceof Double && b instanceof Double ? (Object) ((Double) a * (Double) b) : arith(1, a, b); }
    static Object div(Object a, Object b) { return arith(2, a, b); }
    static Object mod(Object a, Object b) { return arith(3, a, b); }
    static Object pow(Object a, Object b) { return arith(4, a, b); }
    static Object band(Object a, Object b) { return arith(5, a, b); }
    static Object bor(Object a, Object b) { return arith(6, a, b); }
    static Object bxor(Object a, Object b) { return arith(7, a, b); }
    static Object shl(Object a, Object b) { return arith(8, a, b); }
    static Object shr(Object a, Object b) { return arith(9, a, b); }
    static Object ushr(Object a, Object b) { return arith(10, a, b); }
    static Object n_pow(Object a, Object b) { double x = (Double) a, y = (Double) b; if (!SYSTEM_MATH) return JsMath.m_pow(x, y); return y != y || (Math.abs(x) == 1 && Double.isInfinite(y)) ? Double.NaN : Math.pow(x, y); }
    static Object num(Object v) { v = n_prim(v, "number"); if (v instanceof BigInteger) throw error("TypeError", "Cannot convert a BigInt value to a number"); return toNum(v); }
    static Object neg(Object v) { v = numeric(v); return v instanceof BigInteger ? ((BigInteger) v).negate() : (Object) (-(Double) v); }
    static Object bitnot(Object v) { v = numeric(v); return v instanceof BigInteger ? ((BigInteger) v).not() : (Object) (double) ~int32((Double) v); }
    static Object inc(Object v) { v = numeric(v); return v instanceof BigInteger ? ((BigInteger) v).add(BigInteger.ONE) : (Object) ((Double) v + 1); }
    static Object dec(Object v) { v = numeric(v); return v instanceof BigInteger ? ((BigInteger) v).subtract(BigInteger.ONE) : (Object) ((Double) v - 1); }

    static boolean seq(Object a, Object b) {
        if (a == b) return !(a instanceof Double) || !((Double) a).isNaN();
        if (a instanceof Double) return b instanceof Double && ((Double) a).doubleValue() == ((Double) b).doubleValue();
        if (a instanceof Obj || b instanceof Obj) return false;
        return a.equals(b);
    }
    static boolean sne(Object a, Object b) { return !seq(a, b); }
    static boolean eq(Object a, Object b) {
        if (nullish(a) || nullish(b)) { if (a instanceof Missing) trap(((Missing) a).name); if (b instanceof Missing) trap(((Missing) b).name); return nullish(a) && nullish(b); }
        if (a.getClass() == b.getClass() || (a instanceof Obj && b instanceof Obj)) return seq(a, b);
        if (a instanceof Obj) return eq(n_prim(a, "default"), b);
        if (b instanceof Obj) return eq(a, n_prim(b, "default"));
        if (a instanceof Sym || b instanceof Sym) return false;
        if (a instanceof BigInteger || b instanceof BigInteger) { double y = toNum(a instanceof BigInteger ? b : a); BigInteger x = (BigInteger) (a instanceof BigInteger ? a : b); return y == Math.rint(y) && !Double.isInfinite(y) && new BigDecimal(y).toBigInteger().equals(x); }
        return toNum(a) == toNum(b);
    }
    static boolean ne(Object a, Object b) { return !eq(a, b); }
    /** -1, 0, 1, or 2 when the two have no order. */
    private static int cmp(Object a, Object b) {
        if (a instanceof Double && b instanceof Double) { double x = (Double) a, y = (Double) b; return x < y ? -1 : x > y ? 1 : x == y ? 0 : 2; }
        a = n_prim(a, "number"); b = n_prim(b, "number");
        if (a instanceof String && b instanceof String) return Integer.signum(((String) a).compareTo((String) b));
        if (a instanceof BigInteger && b instanceof BigInteger) return ((BigInteger) a).compareTo((BigInteger) b);
        if (a instanceof BigInteger || b instanceof BigInteger) {
            double o = toNum(a instanceof BigInteger ? b : a); if (o != o) return 2;
            int r = Double.isInfinite(o) ? (o > 0 ? -1 : 1) : new BigDecimal((BigInteger) (a instanceof BigInteger ? a : b)).compareTo(new BigDecimal(o));
            return a instanceof BigInteger ? r : -r;
        }
        double x = toNum(a), y = toNum(b); return x < y ? -1 : x > y ? 1 : x == y ? 0 : 2;
    }
    static boolean lt(Object a, Object b) { return cmp(a, b) == -1; }
    static boolean gt(Object a, Object b) { return cmp(a, b) == 1; }
    static boolean le(Object a, Object b) { int c = cmp(a, b); return c == -1 || c == 0; }
    static boolean ge(Object a, Object b) { int c = cmp(a, b); return c == 1 || c == 0; }

    static boolean instanceOf(Object v, Object c) {
        if (!(c instanceof Obj)) throw error("TypeError", "Right-hand side of 'instanceof' is not " + (c instanceof Obj ? "callable" : "an object"));
        if (c instanceof Missing) trap(((Missing) c).name);
        Object h = get(c, hasInstance);
        if (h != UNDEF && h != NULL) return truthy(call(h, c, v));
        if (!callable(c)) throw error("TypeError", "Right-hand side of 'instanceof' is not callable");
        if (!(v instanceof Obj)) return false;
        Object p = get(c, "prototype");
        if (!(p instanceof Obj)) throw error("TypeError", "Function has non-object prototype '" + str(p) + "' in instanceof check");
        for (Object o = n_proto(v); o instanceof Obj; o = n_proto(o)) if (o == p) return true;
        return false;
    }
    static boolean hasProp(Object k, Object o) {
        if (!(o instanceof Obj)) throw error("TypeError", "Cannot use 'in' operator to search for '" + str(k) + "' in " + str(o));
        return has((Obj) o, propkey(k));
    }
    static boolean has(Obj o, Object k) {
        for (; o != null; o = o.proto) {
            if (o instanceof Missing) trap(((Missing) o).name);
            if (o instanceof Proxy) return truthy(call(intrinsics.get("proxy"), UNDEF, "has", o, k));
            if (ownValue(o, k) != null) return true;
        }
        return false;
    }

    /* ---- properties ---- */
    static int index(Object k) { // the array index that a key names, or -1
        if (!(k instanceof String)) return -1;
        String s = (String) k; int n = s.length();
        if (n == 0 || n > 9) return -1;
        int r = 0;
        for (int i = 0; i < n; i++) { char c = s.charAt(i); if (c < '0' || c > '9') return -1; r = r * 10 + c - '0'; }
        return n > 1 && s.charAt(0) == '0' ? -1 : r;
    }
    /** The own property as stored (a value or a Prop), or null. */
    static Object ownValue(Obj o, Object k) {
        if (o instanceof Arr) {
            Arr a = (Arr) o; int i = index(k);
            if (i >= 0) return i < a.n && a.a[i] != HOLE ? a.a[i] : null;
            if ("length".equals(k)) return new Prop((double) a.n, a.elt > 0 ? 0 : a.lengthFixed ? 0 : 1);
        }
        return o.own(k);
    }
    private static String describe(Object k) { return k instanceof Sym ? "Symbol(" + ((Sym) k).text + ")" : String.valueOf(k); }
    static Object get(Object o, Object k) {
        if (k instanceof Double) {
            double d = (Double) k; int i = (int) d;
            if (i == d && i >= 0) {
                if (o instanceof Arr) { Arr a = (Arr) o; if (i < a.n && a.a[i] != HOLE) { Object v = a.a[i]; return v instanceof Prop ? value((Prop) v, o) : v; } }
                else if (o instanceof String) { String s = (String) o; if (i < s.length()) return one(s.charAt(i)); }
            }
        }
        if ("length".equals(k)) {
            if (o instanceof Arr) return (double) ((Arr) o).n;
            if (o instanceof String) return (double) ((String) o).length();
        }
        if (o == UNDEF || o == NULL) throw error("TypeError", "Cannot read properties of " + o + " (reading '" + describe(propkey(k)) + "')");
        k = propkey(k);
        if (o instanceof Obj) return n_getWith(o, k, o);
        if (o instanceof String) {
            if ("length".equals(k)) return (double) ((String) o).length();
            int i = index(k); if (i >= 0) return i < ((String) o).length() ? one(((String) o).charAt(i)) : UNDEF;
        }
        return n_getWith(protoOf(o), k, o);
    }
    private static final String[] ONE = new String[256];
    private static String one(char c) { if (c > 255) return String.valueOf(c); String s = ONE[c]; return s != null ? s : (ONE[c] = String.valueOf(c)); }
    private static Object value(Prop p, Object self) { return p.value != null ? p.value : p.get == UNDEF ? UNDEF : call(p.get, self); }
    static Object n_getWith(Object from, Object k, Object self) {
        for (Obj o = (Obj) from; o != null; o = o.proto) {
            if (o instanceof Proxy) return call(intrinsics.get("proxy"), UNDEF, "get", o, k, self);
            if (o instanceof Missing) return "__esModule".equals(k) ? (Object) true : k instanceof Sym ? UNDEF : new Missing(((Missing) o).name + "." + k);
            Object v = ownValue(o, k);
            if (v != null) return v instanceof Prop ? value((Prop) v, self) : v;
        }
        return UNDEF;
    }
    static Object set(Object o, Object k, Object v) {
        if (o instanceof Arr && k instanceof Double) {
            Arr a = (Arr) o; double d = (Double) k; int i = (int) d;
            if (i == d && i >= 0 && i < a.n && a.a[i] != HOLE && !(a.a[i] instanceof Prop) && !a.lengthFixed) { a.a[i] = a.elt > 0 ? coerce(a.elt, v) : v; return UNDEF; }
        }
        if (o == UNDEF || o == NULL) throw error("TypeError", "Cannot set properties of " + o + " (setting '" + describe(propkey(k)) + "')");
        k = propkey(k);
        if (!(o instanceof Obj)) return UNDEF;
        if (!n_setWith(o, k, v, o)) throw error("TypeError", ownValue((Obj) o, k) == null ? "Cannot add property " + describe(k) + ", object is not extensible" : "Cannot assign to read only property '" + describe(k) + "' of object");
        return UNDEF;
    }
    static boolean n_setWith(Object from, Object k, Object v, Object self) {
        for (Obj o = (Obj) from; o != null; o = o.proto) {
            if (o instanceof Proxy) return truthy(call(intrinsics.get("proxy"), UNDEF, "set", o, k, v, self));
            if (o instanceof Missing) trap(((Missing) o).name);
            Object p = ownValue(o, k);
            if (p == null) continue;
            if (p instanceof Prop) {
                Prop q = (Prop) p;
                if (q.value == null) { if (q.set == UNDEF) return false; call(q.set, self, v); return true; }
                if ((q.flags & 1) == 0) return false;
                if (o == self && !(o instanceof Arr && "length".equals(k))) { q.value = v; return true; }
            }
            break;
        }
        if (!(self instanceof Obj)) return false;
        return create((Obj) self, k, v);
    }
    static Object coerce(int elt, Object v) {
        double d = toNum(v);
        switch (elt) {
            case 1: return (double) (int32(d) & 255); case 2: return (double) (byte) int32(d); case 3: return d != d ? 0.0 : Math.rint(Math.max(0, Math.min(255, d)));
            case 4: return (double) (short) int32(d); case 5: return (double) (int32(d) & 65535); case 6: return (double) int32(d); case 7: return (double) (int32(d) & 0xffffffffL); case 8: return (double) (float) d; default: return d;
        }
    }
    private static boolean create(Obj o, Object k, Object v) { // a plain own property
        if (o instanceof Arr) {
            Arr a = (Arr) o; int i = index(k);
            if (i >= 0) {
                if (a.elt > 0) { if (i < a.n) a.a[i] = coerce(a.elt, v); return true; }
                if (i >= a.n) { if (a.fixed || a.lengthFixed) return false; if (i == a.n) { a.add(v); return true; } if (i > a.n + 50000000) trap("an array with a hole of " + (i - a.n) + " places"); a.resize(i + 1); }
                else if (a.a[i] == HOLE && a.fixed) return false;
                a.a[i] = v; return true;
            }
            if ("length".equals(k)) {
                double d = toNum(v); if (d < 0 || d != Math.rint(d) || d > 4294967295.0) throw error("RangeError", "Invalid array length");
                if (d > 200000000) trap("an array of " + numText(d) + " places");
                if (a.lengthFixed) return false; a.resize((int) d); return true;
            }
        }
        if (o.fixed && o.own(k) == null) return false;
        o.put(k, v); return true;
    }
    /** Defines a property of an object literal. */
    static Object put(Object o, Object k, Object v) { ((Obj) o).put(propkey(k), v); return UNDEF; }
    static Object setProtoLit(Object o, Object p) { if (p instanceof Obj) ((Obj) o).proto = (Obj) p; else if (p == NULL) ((Obj) o).proto = null; return UNDEF; }
    static Object defGet(Object o, Object k, Object f) { return half(o, k, f, true); }
    static Object defSet(Object o, Object k, Object f) { return half(o, k, f, false); }
    private static Object half(Object o, Object k, Object f, boolean get) {
        k = propkey(k); Object old = ((Obj) o).own(k); Prop p = old instanceof Prop && ((Prop) old).value == null ? (Prop) old : new Prop(null, 6);
        if (p.get == null) { p.get = UNDEF; p.set = UNDEF; }
        if (get) p.get = f; else p.set = f;
        ((Obj) o).put(k, p); return UNDEF;
    }
    static boolean del(Object o, Object k) {
        if (o == UNDEF || o == NULL) throw error("TypeError", "Cannot convert undefined or null to object");
        if (!(o instanceof Obj)) return true;
        k = propkey(k);
        if (o instanceof Proxy) return truthy(call(intrinsics.get("proxy"), UNDEF, "deleteProperty", o, k));
        Object p = ownValue((Obj) o, k);
        if (p == null) return true;
        if (p instanceof Prop && (((Prop) p).flags & 4) == 0) throw error("TypeError", "Cannot delete property '" + describe(k) + "' of " + str(call(get(objectProto, "toString"), o)));
        if (o instanceof Arr) { int i = index(k); if (i >= 0) { ((Arr) o).a[i] = HOLE; return true; } }
        return ((Obj) o).remove(k);
    }
    static Object global(Object name) {
        Object v = ownValue(globalObject, name);
        if (v != null) return v instanceof Prop ? value((Prop) v, globalObject) : v;
        if (UNMAPPED.contains(name)) return new Missing((String) name);
        throw error("ReferenceError", name + " is not defined");
    }
    static Object globalOr(Object name) { Object v = ownValue(globalObject, name); return v != null ? v instanceof Prop ? value((Prop) v, globalObject) : v : UNMAPPED.contains(name) ? new Missing((String) name) : UNDEF; }
    static Object setGlobal(Object name, Object v) { return set(globalObject, name, v); }

    static Object forIn(Object o) {
        Arr r = new Arr(new Object[8], 0);
        if (nullish(o)) return r;
        java.util.Set<Object> seen = new java.util.HashSet<>();
        for (Object p = n_box(o); p instanceof Obj; p = n_proto(p)) {
            if (p instanceof Missing) trap(((Missing) p).name);
            if (p instanceof Proxy) { Arr ks = (Arr) call(get(global("Object"), "keys"), UNDEF, p); for (int i = 0; i < ks.n; i++) if (seen.add(ks.a[i])) r.add(ks.a[i]); break; }
            if (p != objectProto || ((Obj) p).props.size() > 0) {
                Arr on = (Arr) n_keys(p, 0.0), all = p == o || ((Obj) p).proto == null ? on : (Arr) n_keys(p, 1.0);
                for (int i = 0; i < on.n; i++) if (!seen.contains(on.a[i])) r.add(on.a[i]);
                for (int i = 0; i < on.n; i++) seen.add(on.a[i]);
                for (int i = 0; i < all.n; i++) seen.add(all.a[i]);
            }
        }
        r.slot = n_box(o);
        return r;
    }
    static Object forNext(Object keys, Object at) {
        Arr ks = (Arr) keys; int i = (int) (double) (Double) at;
        return i < ks.n ? ks.a[i] : UNDEF;
    }

    /* ---- calls ---- */
    static boolean callable(Object f) { return f instanceof Fn || (f instanceof Proxy && ((Proxy) f).callable); }
    static Object call(Object f, Object self, Object... args) {
        if (f instanceof Fn) return ((Fn) f).code.run((Fn) f, self, args);
        if (f instanceof Missing) return trap(((Missing) f).name);
        if (callable(f)) return call(intrinsics.get("proxy"), UNDEF, "apply", f, self, arr(args));
        throw error("TypeError", kind(f) + " is not a function");
    }
    private static String kind(Object f) { return f instanceof String ? "\"" + f + "\"" : f instanceof Obj ? "object" : f instanceof Sym ? "Symbol()" : String.valueOf(f instanceof Double ? numText((Double) f) : f); }
    static Object callm(Object o, Object k, Object... args) {
        Object f = get(o, k);
        if (f instanceof Fn) return ((Fn) f).code.run((Fn) f, o, args);
        if (f instanceof Missing || callable(f)) return call(f, o, args);
        throw error("TypeError", describe(propkey(k)) + " is not a function");
    }
    static Object make(Object f, Object... args) { return n_construct(f, arr(args), f); }
    static Object n_construct(Object f, Object list, Object target) {
        Arr args = (Arr) list; Object[] a = args.a.length == args.n ? args.a : Arrays.copyOf(args.a, args.n);
        if (f instanceof Missing) return trap(((Missing) f).name);
        if (!callable(f)) throw error("TypeError", kind(f) + " is not a constructor");
        if (f instanceof Proxy) { Object r = call(intrinsics.get("proxy"), UNDEF, "construct", f, list, target); if (!(r instanceof Obj)) throw error("TypeError", "proxy [[Construct]] must return an object"); return r; }
        Object p = get(target, "prototype");
        Obj self = new Obj(p instanceof Obj ? (Obj) p : objectProto);
        Object r = ((Fn) f).code.run((Fn) f, self, a);
        return r instanceof Obj ? r : self;
    }
    static Object n_apply(Object f, Object self, Object list) { Arr a = (Arr) list; Object[] v = Arrays.copyOf(a.a, a.n); for (int i = 0; i < v.length; i++) if (v[i] == HOLE) v[i] = UNDEF; return call(f, self, v); }

    /* ---- what the library in Prelude is built on ---- */
    static Object n_global() { return globalObject; }
    static Object n_objectProto() { return objectProto; }
    static Object n_functionProto() { return functionProto; }
    static Object n_arrayProto() { return arrayProto; }
    static Object n_missing(Object name) { return missing(name); }
    static Object n_trap(Object what) { return trap(what); }
    static Object n_intrinsic(Object name, Object v) {
        intrinsics.put((String) name, v);
        switch ((String) name) {
            case "string": stringProto = (Obj) v; break; case "number": numberProto = (Obj) v; break; case "boolean": booleanProto = (Obj) v; break;
            case "symbol": symbolProto = (Obj) v; break; case "bigint": bigintProto = (Obj) v; break; case "@toPrimitive": toPrimitive = v; break; case "@hasInstance": hasInstance = v; break; default:
        }
        return UNDEF;
    }
    static Object n_objNew(Object p) { return new Obj(p instanceof Obj ? (Obj) p : null); }
    static Object n_proto(Object o) { if (o instanceof Proxy) return call(intrinsics.get("proxy"), UNDEF, "getPrototypeOf", o); Obj p = ((Obj) o).proto; return p == null ? NULL : p; }
    static Object n_setProto(Object o, Object p) {
        for (Object q = p; q instanceof Obj; q = ((Obj) q).proto == null ? NULL : ((Obj) q).proto) if (q == o) throw error("TypeError", "Cyclic __proto__ value");
        ((Obj) o).proto = p instanceof Obj ? (Obj) p : null; return UNDEF;
    }
    static Object n_keys(Object v, Object mode) {
        Obj o = (Obj) v; int m = (int) (double) (Double) mode; Arr r = new Arr(new Object[8], 0);
        if (o instanceof Missing) trap(((Missing) o).name);
        if (o instanceof Arr && m != 2) { Arr a = (Arr) o; for (int i = 0; i < a.n; i++) if (a.a[i] != HOLE && (m == 1 || !(a.a[i] instanceof Prop) || (((Prop) a.a[i]).flags & 2) != 0)) r.add(Integer.toString(i)); if (m == 1) r.add("length"); }
        if (m == 1 && o instanceof Fn) o.own("prototype");
        if (o.props == null) return r;
        List<Object> late = null; List<Integer> nums = null;
        for (Map.Entry<Object, Object> e : o.props.entrySet()) {
            Object k = e.getKey();
            if ((k instanceof Sym) != (m == 2)) continue;
            if (m == 0 && e.getValue() instanceof Prop && (((Prop) e.getValue()).flags & 2) == 0) continue;
            int i = index(k);
            if (i >= 0) { if (nums == null) nums = new ArrayList<>(); nums.add(i); } else { if (late == null) late = new ArrayList<>(); late.add(k); }
        }
        if (nums != null) { nums.sort(null); for (int i : nums) r.add(Integer.toString(i)); }
        if (late != null) for (Object k : late) r.add(k);
        return r;
    }
    static Object n_getOwn(Object o, Object k) {
        if (o instanceof Missing) trap(((Missing) o).name);
        Object p = ownValue((Obj) o, k);
        if (p == null) return UNDEF;
        if (!(p instanceof Prop)) return arr(p, true, true, !(o instanceof Arr && ((Arr) o).elt > 0) );
        Prop q = (Prop) p; boolean e = (q.flags & 2) != 0, c = (q.flags & 4) != 0;
        return q.value != null ? arr(q.value, (q.flags & 1) != 0, e, c) : arr(UNDEF, false, e, c, q.get, q.set);
    }
    static Object n_define(Object v, Object k, Object value, Object flags) {
        Obj o = (Obj) v; int f = (int) (double) (Double) flags;
        if (o instanceof Fn && "prototype".equals(k)) ((Fn) o).fixedPrototype = true;
        if (o instanceof Arr) {
            Arr a = (Arr) o; int i = index(k);
            if (i >= 0) { if (i >= a.n) a.resize(i + 1); a.a[i] = f == 7 ? value : new Prop(value, f); return UNDEF; }
            if ("length".equals(k)) { if (toNum(value) != a.n) create(a, k, value); if ((f & 1) == 0) a.lengthFixed = true; return UNDEF; }
        }
        o.put(k, f == 7 ? value : new Prop(value, f)); return UNDEF;
    }
    static Object n_defineAcc(Object v, Object k, Object get, Object set, Object flags) {
        Prop p = new Prop(null, (int) (double) (Double) flags); p.get = get; p.set = set;
        if (v instanceof Arr && index(k) >= 0) { Arr a = (Arr) v; int i = index(k); if (i >= a.n) a.resize(i + 1); a.a[i] = p; } else ((Obj) v).put(k, p);
        return UNDEF;
    }
    static Object n_ext(Object o) { return !((Obj) o).fixed; }
    static Object n_noExt(Object o) { ((Obj) o).fixed = true; return UNDEF; }
    static Object n_cls(Object o) { return o instanceof Obj ? ((Obj) o).cls : ""; }
    static Object n_setCls(Object o, Object s) { ((Obj) o).cls = (String) s; return UNDEF; }
    static Object n_slot(Object o) { return o instanceof Obj ? ((Obj) o).slot : UNDEF; }
    static Object n_setSlot(Object o, Object v) { ((Obj) o).slot = v; return UNDEF; }
    static Object n_isObj(Object v) { return v instanceof Obj; }
    static Object n_isArr(Object v) { return v instanceof Arr && ((Arr) v).elt == 0; }
    static Object n_elt(Object v) { return v instanceof Arr ? (double) ((Arr) v).elt : 0.0; }
    static Object n_typed(Object kind, Object n) { int m = (int) (double) (Double) n; Object[] a = new Object[m]; Arrays.fill(a, 0.0); Arr r = new Arr(a, m); r.elt = (int) (double) (Double) kind; r.cls = "Typed"; return r; }
    static Object n_isProxy(Object v) { return v instanceof Proxy; }
    static Object n_proxy(Object slot, Object callable) { Proxy p = new Proxy((Boolean) callable); p.slot = slot; return p; }
    static Object n_propKey(Object k) { return propkey(k); }
    static Object n_del(Object o, Object k) { try { return del(o, k); } catch (Throw t) { return false; } }
    static Object n_slice(Object v, Object a, Object b) {
        int i = (int) (double) (Double) a, j = (int) (double) (Double) b;
        if (!(v instanceof Arr)) { Arr r = new Arr(new Object[Math.max(0, j - i)], 0); for (; i < j; i++) r.add(get(v, (double) i)); return r; }
        Arr s = (Arr) v; j = Math.min(j, s.n); if (i >= j) return new Arr(new Object[0], 0);
        Object[] c = Arrays.copyOfRange(s.a, i, j);
        for (int q = 0; q < c.length; q++) if (c[q] instanceof Prop) c[q] = value((Prop) c[q], v);
        return new Arr(c, c.length);
    }
    static Object n_splice(Object v, Object at, Object del, Object items) {
        if (!(v instanceof Arr)) return trap("splice of an object that is not an array");
        Arr s = (Arr) v, add = (Arr) items; int i = (int) (double) (Double) at, d = Math.min((int) (double) (Double) del, s.n - i), m = s.n - d + add.n;
        if (s.lengthFixed || s.fixed) throw error("TypeError", "Cannot add/remove sealed array elements");
        Object[] gone = Arrays.copyOfRange(s.a, i, i + d), a = s.a;
        if (m > a.length) a = Arrays.copyOf(a, Math.max(m, a.length * 2));
        System.arraycopy(s.a, i + d, a, i + add.n, s.n - i - d);
        System.arraycopy(add.a, 0, a, i, add.n);
        if (m < s.n) Arrays.fill(a, m, s.n, null);
        s.a = a; s.n = m;
        return new Arr(gone, d);
    }
    static Object n_sub(Object s, Object a, Object b) { return ((String) s).substring((int) (double) (Double) a, (int) (double) (Double) b); }
    static Object n_code(Object s, Object i) { return (double) ((String) s).charAt((int) (double) (Double) i); }
    static Object n_index(Object s, Object t, Object i) { return (double) ((String) s).indexOf((String) t, (int) (double) (Double) i); }
    static Object n_fromCodes(Object v) { Arr a = (Arr) v; char[] c = new char[a.n]; for (int i = 0; i < c.length; i++) c[i] = (char) int32(toNum(a.a[i])); return new String(c); }
    static Object n_lower(Object s) { return ((String) s).toLowerCase(java.util.Locale.ROOT); }
    static Object n_upper(Object s) { return ((String) s).toUpperCase(java.util.Locale.ROOT); }
    static Object n_norm(Object s, Object f) { return java.text.Normalizer.normalize((String) s, java.text.Normalizer.Form.valueOf((String) f)); }
    static Object n_join(Object v, Object sep) { Arr a = (Arr) v; StringBuilder b = new StringBuilder(); String s = (String) sep; for (int i = 0; i < a.n; i++) { if (i > 0) b.append(s); b.append((String) a.a[i]); } return b.toString(); }
    static Object n_exact(Object x) { return new BigDecimal((Double) x).setScale(60, RoundingMode.HALF_EVEN).toPlainString(); }
    /** V8 computes these alike on every system; a Python program gets those of the C library, as CPython does. */
    static final boolean SYSTEM_MATH = false;
    static double v8Math(int id, double x) {
        switch (id) { case 3: return JsMath.m_cbrt(x); case 4: return JsMath.m_sin(x); case 5: return JsMath.m_cos(x); case 6: return JsMath.m_tan(x); case 7: return JsMath.m_asin(x); case 8: return JsMath.m_acos(x); case 9: return JsMath.m_atan(x); case 10: return JsMath.m_sinh(x); case 11: return JsMath.m_cosh(x); case 12: return JsMath.m_tanh(x); case 13: return JsMath.m_asinh(x); case 14: return JsMath.m_acosh(x); case 15: return JsMath.m_atanh(x); case 16: return JsMath.m_exp(x); case 17: return JsMath.m_expm1(x); case 18: return JsMath.m_log(x); case 19: return JsMath.m_log2(x); case 20: return JsMath.m_log10(x); case 21: return JsMath.m_log1p(x); default: return x; }
    }
    static Object n_math(Object id, Object v) {
        double x = (Double) v; if (!SYSTEM_MATH && (Double) id > 2 && (Double) id < 22) return v8Math((int) (double) (Double) id, x);
        switch ((int) (double) (Double) id) {
            case 0: return Math.floor(x); case 1: return Math.ceil(x); case 2: return Math.sqrt(x); case 3: return Math.cbrt(x); case 4: return Math.sin(x); case 5: return Math.cos(x); case 6: return Math.tan(x);
            case 7: return Math.asin(x); case 8: return Math.acos(x); case 9: return Math.atan(x); case 10: return Math.sinh(x); case 11: return Math.cosh(x); case 12: return Math.tanh(x);
            case 13: return x == 0 || Double.isInfinite(x) ? x : Math.copySign(Math.log(Math.abs(x) + Math.sqrt(x * x + 1)), x); case 14: return Math.log(x + Math.sqrt(x * x - 1)); case 15: return x == 0 ? x : 0.5 * Math.log((1 + x) / (1 - x));
            case 16: return Math.exp(x); case 17: return Math.expm1(x); case 18: return Math.log(x);
            case 19: { double r = Math.log(x) / Math.log(2), n = Math.rint(r); return Math.abs(r - n) < 1e-9 && Math.pow(2, n) == x ? n : r; }
            case 20: return Math.log10(x); case 21: return Math.log1p(x); default: return (double) (float) x;
        }
    }
    static Object n_atan2(Object a, Object b) { return SYSTEM_MATH ? Math.atan2((Double) a, (Double) b) : JsMath.m_atan2((Double) a, (Double) b); }
    static Object n_random() { return Math.random(); }
    static Object n_sym(Object text) { return new Sym(text); }
    static Object n_symDesc(Object s) { return ((Sym) s).text; }
    static Object n_bigNum(Object v) { return ((BigInteger) v).doubleValue(); }
    static Object n_bigStr(Object v, Object r) { return ((BigInteger) v).toString((int) (double) (Double) r); }
    static Object n_bigFrom(Object v) {
        if (v instanceof BigInteger) return v;
        if (v instanceof Boolean) return (Boolean) v ? BigInteger.ONE : BigInteger.ZERO;
        if (v instanceof Double) { double d = (Double) v; if (d != Math.rint(d) || Double.isInfinite(d)) throw error("RangeError", "The number " + numText(d) + " cannot be converted to a BigInt because it is not an integer"); return new BigDecimal(d).toBigInteger(); }
        if (v instanceof String) { String s = ((String) v).trim(); try { return s.isEmpty() ? BigInteger.ZERO : s.startsWith("0x") || s.startsWith("0X") ? new BigInteger(s.substring(2), 16) : s.startsWith("0b") ? new BigInteger(s.substring(2), 2) : s.startsWith("0o") ? new BigInteger(s.substring(2), 8) : new BigInteger(s); } catch (NumberFormatException e) { throw error("SyntaxError", "Cannot convert " + v + " to a BigInt"); } }
        throw error("TypeError", "Cannot convert " + str(v) + " to a BigInt");
    }

    /** Insertion-ordered table behind Map and Set; removed places stay so that running iterators keep their position. */
    static final class Table extends Obj {
        final HashMap<Object, Integer> at = new HashMap<>(); Object[] ks = new Object[8], vs = new Object[8]; int n;
        Table() { super(null); }
        static Object norm(Object k) { return k instanceof Double && (Double) k == 0 ? (Object) 0.0 : k; }
    }
    static Object n_map() { return new Table(); }
    static Object n_mapGet(Object m, Object k) { Integer i = ((Table) m).at.get(Table.norm(k)); return i == null ? UNDEF : ((Table) m).vs[i]; }
    static Object n_mapIdx(Object m, Object k) { Integer i = ((Table) m).at.get(Table.norm(k)); return i == null ? -1.0 : (double) i; }
    static Object n_mapSet(Object m, Object k, Object v) {
        Table t = (Table) m; k = Table.norm(k); Integer i = t.at.get(k);
        if (i != null) { t.vs[i] = v; return UNDEF; }
        if (t.n == t.ks.length) { t.ks = Arrays.copyOf(t.ks, t.n * 2); t.vs = Arrays.copyOf(t.vs, t.n * 2); }
        t.at.put(k, t.n); t.ks[t.n] = k; t.vs[t.n++] = v; return UNDEF;
    }
    static Object n_mapDel(Object m, Object k) { Table t = (Table) m; Integer i = t.at.remove(Table.norm(k)); if (i == null) return false; t.ks[i] = null; t.vs[i] = null; return true; }
    static Object n_mapClear(Object m) { Table t = (Table) m; t.at.clear(); Arrays.fill(t.ks, null); Arrays.fill(t.vs, null); return UNDEF; }
    static Object n_mapSize(Object m) { return (double) ((Table) m).at.size(); }
    static Object n_mapEnd(Object m) { return (double) ((Table) m).n; }
    static Object n_mapLive(Object m, Object i) { return ((Table) m).ks[(int) (double) (Double) i] != null; }
    static Object n_mapKey(Object m, Object i) { return ((Table) m).ks[(int) (double) (Double) i]; }
    static Object n_mapVal(Object m, Object i) { return ((Table) m).vs[(int) (double) (Double) i]; }

    /* ---- the outside ---- */
    private static final java.io.PrintStream out = new java.io.PrintStream(new java.io.FileOutputStream(java.io.FileDescriptor.out), false);
    private static final StringBuilder pending = new StringBuilder();
    static void flush() { if (pending.length() > 0) { byte[] b = pending.toString().getBytes(StandardCharsets.UTF_8); out.write(b, 0, b.length); pending.setLength(0); } out.flush(); }
    static Object n_write(Object fd, Object s) { if ((Double) fd == 1) { pending.append((String) s); if (pending.length() > 8192) flush(); } else { flush(); byte[] b = ((String) s).getBytes(StandardCharsets.UTF_8); System.err.write(b, 0, b.length); System.err.flush(); } return UNDEF; }
    static Object n_exit(Object c) { flush(); Runtime.getRuntime().halt((int) (double) (Double) c); return UNDEF; }
    static Object n_read(Object p) { try { byte[] b = "".equals(p) ? System.in.readAllBytes() : Files.readAllBytes(Path.of((String) p)); Object[] a = new Object[b.length]; for (int i = 0; i < b.length; i++) a[i] = (double) (b[i] & 255); return new Arr(a, a.length); } catch (java.io.IOException | java.nio.file.InvalidPathException e) { return UNDEF; } }
    static Object n_save(Object p, Object v) { Arr a = (Arr) v; byte[] b = new byte[a.n]; for (int i = 0; i < b.length; i++) b[i] = (byte) int32(toNum(a.a[i])); try { Files.write(Path.of((String) p), b); return true; } catch (java.io.IOException | java.nio.file.InvalidPathException e) { return false; } }
    static Object n_exists(Object p) { try { return Files.exists(Path.of((String) p)); } catch (java.nio.file.InvalidPathException e) { return false; } }
    static Object n_env() { Obj o = new Obj(objectProto); for (Map.Entry<String, String> e : System.getenv().entrySet()) o.put(e.getKey(), e.getValue()); return o; }
    static Object n_args() { Arr a = new Arr(new Object[8], 0); a.add("java"); a.add("main"); for (String s : argv) a.add(s); return a; }
    static Object n_platform() { String s = System.getProperty("os.name").toLowerCase(java.util.Locale.ROOT); return s.contains("win") ? "win32" : s.contains("mac") ? "darwin" : "linux"; }
    static Object n_cwd() { return Path.of("").toAbsolutePath().toString(); }
    static Object n_now() { return (double) System.currentTimeMillis(); }
    private static final long BEGIN = System.nanoTime();
    static Object n_perf() { return (System.nanoTime() - BEGIN) / 1e6; }
    static Object n_sleep(Object ms) { flush(); try { Thread.sleep((long) Math.ceil((Double) ms)); } catch (InterruptedException e) { Thread.currentThread().interrupt(); } return UNDEF; }
    static Object n_tz(Object t) { return java.util.TimeZone.getDefault().getOffset((long) (double) (Double) t) / 60000.0; }
    static Object n_tzName(Object t) { java.util.TimeZone z = java.util.TimeZone.getDefault(); return z.getDisplayName(z.inDaylightTime(new java.util.Date((long) (double) (Double) t)), java.util.TimeZone.LONG, java.util.Locale.ENGLISH); }

    /* ---- modules ---- */
    static void start(Code prelude) { call(fn(prelude, "", 0), UNDEF); }
    static void define(String id, Code load) { call(intrinsics.get("defineModule"), UNDEF, id, fn(load, "", 5)); }
    static Object require(Object id) { return call(intrinsics.get("require"), UNDEF, id); }
    static void run(String id) { call(intrinsics.get("main"), UNDEF, id); }
    /** Runs the program on a thread with room for deep recursion. */
    static void guard(Runnable program) { Thread t = new Thread(null, program, "main", 1L << 29); t.start(); }
}
