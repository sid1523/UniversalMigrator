import java.util.*;
import java.util.function.*;
import java.util.stream.*;
import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * Zero-dependency Java 17 runtime backing compiler-backed `umig csharp-java` translations.
 * Preserves C# Math.Round (ties-to-even), Math.Abs overflow checks, LINQ, value-type ref/out,
 * and loud exit-70 traps for unmapped BCL members.
 */
public final class CsRuntime {
    public static final int TRAP_EXIT_CODE = 70;

    public static <T> T trap(String member) {
        System.err.println("TRAP: unmapped .NET BCL member: " + member);
        System.err.flush();
        System.exit(TRAP_EXIT_CODE);
        return null;
    }

    public static final class CsRef<T> {
        public T value;
        public CsRef(T value) { this.value = value; }
        public CsRef() { this.value = null; }
    }

    public static class CsException extends RuntimeException {
        public CsException() { super(); }
        public CsException(String msg) { super(msg); }
        public CsException(String msg, Throwable cause) { super(msg, cause); }
        public String get_Message() { return getMessage(); }
    }
    public static class CsInvalidOperationException extends CsException {
        public CsInvalidOperationException() { super(); }
        public CsInvalidOperationException(String msg) { super(msg); }
    }
    public static class CsArgumentException extends CsException {
        public CsArgumentException() { super(); }
        public CsArgumentException(String msg) { super(msg); }
    }
    public static class CsArgumentNullException extends CsArgumentException {
        public CsArgumentNullException() { super(); }
        public CsArgumentNullException(String msg) { super(msg); }
    }
    public static class CsArgumentOutOfRangeException extends CsArgumentException {
        public CsArgumentOutOfRangeException() { super(); }
        public CsArgumentOutOfRangeException(String msg) { super(msg); }
    }
    public static class CsKeyNotFoundException extends CsException {
        public CsKeyNotFoundException() { super(); }
        public CsKeyNotFoundException(String msg) { super(msg); }
    }
    public static class CsOverflowException extends CsException {
        public CsOverflowException() { super("Arithmetic operation resulted in an overflow."); }
        public CsOverflowException(String msg) { super(msg); }
    }
    public static class CsDivideByZeroException extends CsException {
        public CsDivideByZeroException() { super("Attempted to divide by zero."); }
        public CsDivideByZeroException(String msg) { super(msg); }
    }
    public static class CsFormatException extends CsException {
        public CsFormatException() { super(); }
        public CsFormatException(String msg) { super(msg); }
    }
    public static class CsNotSupportedException extends CsException {
        public CsNotSupportedException() { super(); }
        public CsNotSupportedException(String msg) { super(msg); }
    }

    public static final class CsMath {
        public static final double PI = Math.PI;
        public static final double E = Math.E;

        public static int abs(int x) {
            if (x == Integer.MIN_VALUE) throw new CsOverflowException("Negating the minimum value of a twos complement number is invalid.");
            return Math.abs(x);
        }
        public static long abs(long x) {
            if (x == Long.MIN_VALUE) throw new CsOverflowException("Negating the minimum value of a twos complement number is invalid.");
            return Math.abs(x);
        }
        public static double abs(double x) { return Math.abs(x); }
        public static float abs(float x) { return Math.abs(x); }

        public static double round(double x) {
            if (Double.isNaN(x) || Double.isInfinite(x)) return x;
            // C# default Math.Round uses MidpointRounding.ToEven (banker's rounding).
            return Math.rint(x);
        }
        public static double round(double x, int digits) {
            if (Double.isNaN(x) || Double.isInfinite(x)) return x;
            return BigDecimal.valueOf(x).setScale(digits, RoundingMode.HALF_EVEN).doubleValue();
        }
        public static double floor(double x) { return Math.floor(x); }
        public static double ceiling(double x) { return Math.ceil(x); }
        public static double truncate(double x) { return x < 0 ? Math.ceil(x) : Math.floor(x); }
        public static double sqrt(double x) { return Math.sqrt(x); }
        public static double pow(double a, double b) { return Math.pow(a, b); }
        public static int min(int a, int b) { return Math.min(a, b); }
        public static long min(long a, long b) { return Math.min(a, b); }
        public static double min(double a, double b) { return Math.min(a, b); }
        public static int max(int a, int b) { return Math.max(a, b); }
        public static long max(long a, long b) { return Math.max(a, b); }
        public static double max(double a, double b) { return Math.max(a, b); }
        public static int clamp(int v, int lo, int hi) { return Math.max(lo, Math.min(hi, v)); }
        public static double clamp(double v, double lo, double hi) { return Math.max(lo, Math.min(hi, v)); }
        public static int sign(int x) { return Integer.compare(x, 0); }
        public static int sign(double x) { return Double.isNaN(x) ? 0 : Double.compare(x, 0.0); }
    }

    public static String str(Object x) {
        if (x == null) return "";
        if (x instanceof Boolean b) return b ? "True" : "False";
        if (x instanceof Double d) {
            if (Double.isNaN(d)) return "NaN";
            if (Double.isInfinite(d)) return d < 0 ? "-Infinity" : "Infinity";
            if (d == 0.0) return "0";
            if (d == Math.rint(d) && Math.abs(d) < 1e15) return String.valueOf(d.longValue());
            return d.toString();
        }
        return x.toString();
    }

    public static String format(String fmt, Object... args) {
        StringBuilder out = new StringBuilder();
        int i = 0;
        while (i < fmt.length()) {
            char c = fmt.charAt(i);
            if (c == '{') {
                if (i + 1 < fmt.length() && fmt.charAt(i + 1) == '{') { out.append('{'); i += 2; continue; }
                int end = fmt.indexOf('}', i + 1);
                if (end < 0) break;
                String token = fmt.substring(i + 1, end);
                String[] parts = token.split(":", 2);
                int idx = Integer.parseInt(parts[0].split(",")[0].trim());
                Object val = idx < args.length ? args[idx] : null;
                if (parts.length == 2 && val instanceof Number n) {
                    String spec = parts[1].trim();
                    if (spec.startsWith("F") || spec.startsWith("f")) {
                        int d = spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 2;
                        out.append(BigDecimal.valueOf(n.doubleValue()).setScale(d, RoundingMode.HALF_EVEN).toPlainString());
                    } else if (spec.startsWith("D") || spec.startsWith("d")) {
                        int w = spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 0;
                        out.append(String.format(Locale.ROOT, "%0" + Math.max(1, w) + "d", n.longValue()));
                    } else if (spec.startsWith("X") || spec.startsWith("x")) {
                        out.append(String.format(Locale.ROOT, "%" + spec.charAt(0), n.intValue()));
                    } else {
                        out.append(str(val));
                    }
                } else {
                    out.append(str(val));
                }
                i = end + 1;
            } else if (c == '}' && i + 1 < fmt.length() && fmt.charAt(i + 1) == '}') {
                out.append('}'); i += 2;
            } else {
                out.append(c); i++;
            }
        }
        return out.toString();
    }

    public static final class CsConsole {
        public static void writeLine() { System.out.println(); }
        public static void writeLine(Object x) { System.out.println(str(x)); }
        public static void writeLine(String fmt, Object... args) { System.out.println(format(fmt, args)); }
        public static void write(Object x) { System.out.print(str(x)); }
        public static void write(String fmt, Object... args) { System.out.print(format(fmt, args)); }
    }

    public static String strJoin(String sep, Iterable<?> items) {
        StringJoiner j = new StringJoiner(sep);
        for (Object item : items) j.add(str(item));
        return j.toString();
    }
    public static String strJoin(String sep, Object[] items) {
        StringJoiner j = new StringJoiner(sep);
        for (Object item : items) j.add(str(item));
        return j.toString();
    }
    public static String[] strSplit(String s, char... seps) {
        if (seps.length == 0) return s.split("\\s+");
        StringBuilder pat = new StringBuilder("[");
        for (char c : seps) pat.append("\\Q").append(c).append("\\E");
        pat.append("]");
        return s.split(pat.toString(), -1);
    }
    public static String[] strSplit(String s, String sep) {
        return s.split(java.util.regex.Pattern.quote(sep), -1);
    }
    public static String strSubstring(String s, int start, int length) {
        return s.substring(start, start + length);
    }
    public static boolean strIsNullOrEmpty(String s) { return s == null || s.isEmpty(); }
    public static boolean strIsNullOrWhiteSpace(String s) { return s == null || s.isBlank(); }

    public static int parseInt(String s) {
        try { return Integer.parseInt(s.trim()); }
        catch (NumberFormatException e) { throw new CsFormatException("Input string was not in a correct format."); }
    }
    public static long parseLong(String s) {
        try { return Long.parseLong(s.trim()); }
        catch (NumberFormatException e) { throw new CsFormatException("Input string was not in a correct format."); }
    }
    public static double parseDouble(String s) {
        try { return Double.parseDouble(s.trim()); }
        catch (NumberFormatException e) { throw new CsFormatException("Input string was not in a correct format."); }
    }
    public static boolean tryParseInt(String s, CsRef<Integer> out) {
        try { out.value = Integer.parseInt(s.trim()); return true; }
        catch (Exception e) { out.value = 0; return false; }
    }

    public static final class CsLinq {
        private static <T> List<T> toListRaw(Iterable<T> src) {
            if (src instanceof List<T> l) return l;
            List<T> out = new ArrayList<>();
            for (T x : src) out.add(x);
            return out;
        }
        public static <T> List<T> toListRaw(T[] src) { return Arrays.asList(src); }
        public static List<Integer> toListRaw(int[] src) {
            List<Integer> out = new ArrayList<>(src.length);
            for (int x : src) out.add(x);
            return out;
        }
        public static List<Double> toListRaw(double[] src) {
            List<Double> out = new ArrayList<>(src.length);
            for (double x : src) out.add(x);
            return out;
        }

        public static <T> List<T> where(Iterable<T> src, Predicate<T> pred) {
            return toListRaw(src).stream().filter(pred).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T> List<T> where(T[] src, Predicate<T> pred) { return where(Arrays.asList(src), pred); }
        public static List<Integer> where(int[] src, Predicate<Integer> pred) { return where(toListRaw(src), pred); }

        public static <T, R> List<R> select(Iterable<T> src, Function<T, R> fn) {
            return toListRaw(src).stream().map(fn).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T, R> List<R> select(T[] src, Function<T, R> fn) { return select(Arrays.asList(src), fn); }
        public static <R> List<R> select(int[] src, Function<Integer, R> fn) { return select(toListRaw(src), fn); }

        public static <T, K extends Comparable<? super K>> List<T> orderBy(Iterable<T> src, Function<T, K> key) {
            return toListRaw(src).stream().sorted(Comparator.comparing(key)).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T, K extends Comparable<? super K>> List<T> orderByDescending(Iterable<T> src, Function<T, K> key) {
            return toListRaw(src).stream().sorted(Comparator.comparing(key).reversed()).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T> List<T> distinct(Iterable<T> src) {
            return toListRaw(src).stream().distinct().collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T> List<T> take(Iterable<T> src, int n) {
            return toListRaw(src).stream().limit(n).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T> List<T> skip(Iterable<T> src, int n) {
            return toListRaw(src).stream().skip(n).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T> List<T> toList(Iterable<T> src) {
            return new ArrayList<>(toListRaw(src));
        }
        public static <T> List<T> toList(int[] src) { return toListRaw(src).stream().map(x -> (T)(Object)x).collect(Collectors.toCollection(ArrayList::new)); }
        public static <T> int count(Iterable<T> src) { return toListRaw(src).size(); }
        public static <T> int count(Iterable<T> src, Predicate<T> pred) { return (int) toListRaw(src).stream().filter(pred).count(); }
        public static <T> boolean any(Iterable<T> src) { return !toListRaw(src).isEmpty(); }
        public static <T> boolean any(Iterable<T> src, Predicate<T> pred) { return toListRaw(src).stream().anyMatch(pred); }
        public static <T> boolean all(Iterable<T> src, Predicate<T> pred) { return toListRaw(src).stream().allMatch(pred); }
        public static <T> T first(Iterable<T> src) {
            List<T> l = toListRaw(src);
            if (l.isEmpty()) throw new CsInvalidOperationException("Sequence contains no elements");
            return l.get(0);
        }
        public static <T> T firstOrDefault(Iterable<T> src) {
            List<T> l = toListRaw(src);
            return l.isEmpty() ? null : l.get(0);
        }
        public static <T> T last(Iterable<T> src) {
            List<T> l = toListRaw(src);
            if (l.isEmpty()) throw new CsInvalidOperationException("Sequence contains no elements");
            return l.get(l.size() - 1);
        }
        public static <T> T aggregate(Iterable<T> src, BinaryOperator<T> fn) {
            return toListRaw(src).stream().reduce(fn).orElseThrow(() -> new CsInvalidOperationException("Sequence contains no elements"));
        }
        public static <T, A> A aggregate(Iterable<T> src, A seed, BiFunction<A, T, A> fn) {
            A acc = seed;
            for (T x : src) acc = fn.apply(acc, x);
            return acc;
        }
        public static int sum(Iterable<Integer> src) {
            int s = 0;
            for (int x : src) s += x;
            return s;
        }
        public static int sum(int[] src) {
            int s = 0;
            for (int x : src) s += x;
            return s;
        }
        public static double sumDouble(Iterable<Double> src) {
            double s = 0;
            for (double x : src) s += x;
            return s;
        }
        public static int min(Iterable<Integer> src) { return Collections.min(toListRaw(src)); }
        public static int max(Iterable<Integer> src) { return Collections.max(toListRaw(src)); }
        public static List<Integer> range(int start, int count) {
            List<Integer> out = new ArrayList<>(count);
            for (int i = 0; i < count; i++) out.add(start + i);
            return out;
        }
        public static <T> List<T> reverse(Iterable<T> src) {
            List<T> out = new ArrayList<>(toListRaw(src));
            Collections.reverse(out);
            return out;
        }
    }

    public static <K, V> boolean dictTryGetValue(Map<K, V> map, K key, CsRef<V> out) {
        if (map.containsKey(key)) {
            out.value = map.get(key);
            return true;
        }
        out.value = null;
        return false;
    }

    public static <K, V> V dictGet(Map<K, V> map, K key) {
        if (!map.containsKey(key)) throw new CsKeyNotFoundException("The given key was not present in the dictionary.");
        return map.get(key);
    }

    public static <K, V> void dictAdd(Map<K, V> map, K key, V val) {
        if (map.containsKey(key)) throw new CsArgumentException("An item with the same key has already been added.");
        map.put(key, val);
    }

    public static <T> T listRemoveAt(List<T> list, int idx) {
        return list.remove(idx);
    }

    public static int idiv(int a, int b) {
        if (b == 0) throw new CsDivideByZeroException();
        return a / b;
    }
    public static long idiv(long a, long b) {
        if (b == 0L) throw new CsDivideByZeroException();
        return a / b;
    }
}
