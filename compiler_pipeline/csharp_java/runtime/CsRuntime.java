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
        public static <T, R> List<R> selectMany(Iterable<T> src, Function<T, Iterable<R>> fn) {
            List<R> out = new ArrayList<>();
            for (T x : src) for (R y : fn.apply(x)) out.add(y);
            return out;
        }
        public static <T, K> List<CsGrouping<K, T>> groupBy(Iterable<T> src, Function<T, K> keyFn) {
            Map<K, List<T>> map = new LinkedHashMap<>();
            for (T x : src) map.computeIfAbsent(keyFn.apply(x), k -> new ArrayList<>()).add(x);
            List<CsGrouping<K, T>> out = new ArrayList<>();
            for (Map.Entry<K, List<T>> e : map.entrySet()) out.add(new CsGrouping<>(e.getKey(), e.getValue()));
            return out;
        }
        public static <T, K, V> Map<K, V> toDictionary(Iterable<T> src, Function<T, K> keyFn, Function<T, V> valFn) {
            Map<K, V> out = new LinkedHashMap<>();
            for (T x : src) dictAdd(out, keyFn.apply(x), valFn.apply(x));
            return out;
        }
        public static <A, B, R> List<R> zip(Iterable<A> first, Iterable<B> second, BiFunction<A, B, R> fn) {
            Iterator<A> ia = first.iterator();
            Iterator<B> ib = second.iterator();
            List<R> out = new ArrayList<>();
            while (ia.hasNext() && ib.hasNext()) out.add(fn.apply(ia.next(), ib.next()));
            return out;
        }
        public static <T> List<T> concat(Iterable<T> first, Iterable<T> second) {
            List<T> out = new ArrayList<>(toListRaw(first));
            out.addAll(toListRaw(second));
            return out;
        }
        public static <T> List<T> union(Iterable<T> first, Iterable<T> second) {
            Set<T> set = new LinkedHashSet<>(toListRaw(first));
            set.addAll(toListRaw(second));
            return new ArrayList<>(set);
        }
        public static <T> List<T> intersect(Iterable<T> first, Iterable<T> second) {
            Set<T> s2 = new HashSet<>(toListRaw(second));
            Set<T> out = new LinkedHashSet<>();
            for (T x : first) if (s2.contains(x)) out.add(x);
            return new ArrayList<>(out);
        }
        public static <T> List<T> except(Iterable<T> first, Iterable<T> second) {
            Set<T> s2 = new HashSet<>(toListRaw(second));
            Set<T> out = new LinkedHashSet<>();
            for (T x : first) if (!s2.contains(x)) out.add(x);
            return new ArrayList<>(out);
        }
        public static double average(Iterable<Integer> src) {
            List<Integer> l = toListRaw(src);
            if (l.isEmpty()) throw new CsInvalidOperationException("Sequence contains no elements");
            return (double) sum(l) / l.size();
        }
        public static <T> T single(Iterable<T> src) {
            List<T> l = toListRaw(src);
            if (l.size() != 1) throw new CsInvalidOperationException("Sequence does not contain a single element");
            return l.get(0);
        }
        public static <T> T singleOrDefault(Iterable<T> src) {
            List<T> l = toListRaw(src);
            if (l.size() > 1) throw new CsInvalidOperationException("Sequence contains more than one element");
            return l.isEmpty() ? null : l.get(0);
        }
        public static <T> T lastOrDefault(Iterable<T> src) {
            List<T> l = toListRaw(src);
            return l.isEmpty() ? null : l.get(l.size() - 1);
        }
        public static <T> T elementAt(Iterable<T> src, int idx) {
            return toListRaw(src).get(idx);
        }
        public static <T> List<T> repeat(T element, int count) {
            List<T> out = new ArrayList<>(count);
            for (int i = 0; i < count; i++) out.add(element);
            return out;
        }
        public static <T> List<T> takeWhile(Iterable<T> src, Predicate<T> pred) {
            List<T> out = new ArrayList<>();
            for (T x : src) { if (!pred.test(x)) break; out.add(x); }
            return out;
        }
        public static <T> List<T> skipWhile(Iterable<T> src, Predicate<T> pred) {
            List<T> out = new ArrayList<>();
            boolean skipping = true;
            for (T x : src) {
                if (skipping && pred.test(x)) continue;
                skipping = false;
                out.add(x);
            }
            return out;
        }
    }

    public static final class CsGrouping<K, T> extends ArrayList<T> {
        private final K key;
        public CsGrouping(K key, Collection<T> items) { super(items); this.key = key; }
        public K get_Key() { return key; }
    }

    public static final class CsGroup {
        private final String value;
        public CsGroup(String value) { this.value = value == null ? "" : value; }
        public String get_Value() { return value; }
        public int get_Length() { return value.length(); }
        @Override public String toString() { return value; }
    }

    public static final class CsMatch {
        private final boolean success;
        private final String value;
        private final int index;
        private final CsGroup[] groups;
        public CsMatch(boolean success, String value, int index, CsGroup[] groups) {
            this.success = success; this.value = value; this.index = index; this.groups = groups;
        }
        public boolean get_Success() { return success; }
        public String get_Value() { return value; }
        public int get_Index() { return index; }
        public int get_Length() { return value.length(); }
        public CsGroup groupAt(int i) { return i < groups.length ? groups[i] : new CsGroup(""); }
        @Override public String toString() { return value; }
    }

    public static final class CsRegex {
        public static boolean isMatch(String input, String pattern) {
            return java.util.regex.Pattern.compile(pattern).matcher(input).find();
        }
        public static CsMatch match(String input, String pattern) {
            java.util.regex.Matcher m = java.util.regex.Pattern.compile(pattern).matcher(input);
            if (!m.find()) return new CsMatch(false, "", 0, new CsGroup[0]);
            CsGroup[] gs = new CsGroup[m.groupCount() + 1];
            for (int i = 0; i <= m.groupCount(); i++) gs[i] = new CsGroup(m.group(i));
            return new CsMatch(true, m.group(0), m.start(), gs);
        }
        public static List<CsMatch> matches(String input, String pattern) {
            java.util.regex.Matcher m = java.util.regex.Pattern.compile(pattern).matcher(input);
            List<CsMatch> out = new ArrayList<>();
            while (m.find()) {
                CsGroup[] gs = new CsGroup[m.groupCount() + 1];
                for (int i = 0; i <= m.groupCount(); i++) gs[i] = new CsGroup(m.group(i));
                out.add(new CsMatch(true, m.group(0), m.start(), gs));
            }
            return out;
        }
        public static String replace(String input, String pattern, String repl) {
            return java.util.regex.Pattern.compile(pattern).matcher(input).replaceAll(repl);
        }
        public static String[] split(String input, String pattern) {
            return java.util.regex.Pattern.compile(pattern).split(input, -1);
        }
    }

    public static final class CsConvert {
        public static String toBase64String(byte[] data) {
            return Base64.getEncoder().encodeToString(data);
        }
        public static byte[] fromBase64String(String s) {
            return Base64.getDecoder().decode(s);
        }
        public static int toInt32(String s) { return parseInt(s); }
        public static int toInt32(String s, int base) { return Integer.parseInt(s.trim(), base); }
        public static int toInt32(double d) { return (int) CsMath.round(d); }
        public static long toInt64(String s) { return parseLong(s); }
        public static double toDouble(String s) { return parseDouble(s); }
        public static boolean toBoolean(int v) { return v != 0; }
        public static String toString(int v, int base) { return Integer.toString(v, base); }
        public static String toString(long v, int base) { return Long.toString(v, base); }
    }

    public static final class CsEncoding {
        private final java.nio.charset.Charset cs;
        public static final CsEncoding UTF8 = new CsEncoding(java.nio.charset.StandardCharsets.UTF_8);
        public static final CsEncoding ASCII = new CsEncoding(java.nio.charset.StandardCharsets.US_ASCII);
        public static final CsEncoding LATIN1 = new CsEncoding(java.nio.charset.StandardCharsets.ISO_8859_1);
        public CsEncoding(java.nio.charset.Charset cs) { this.cs = cs; }
        public byte[] getBytes(String s) { return s.getBytes(cs); }
        public String getString(byte[] bytes) { return new String(bytes, cs); }
        public String getString(byte[] bytes, int off, int count) { return new String(bytes, off, count, cs); }
    }

    public static final class CsBitConverter {
        public static byte[] getBytes(int v) {
            return java.nio.ByteBuffer.allocate(4).order(java.nio.ByteOrder.LITTLE_ENDIAN).putInt(v).array();
        }
        public static byte[] getBytes(long v) {
            return java.nio.ByteBuffer.allocate(8).order(java.nio.ByteOrder.LITTLE_ENDIAN).putLong(v).array();
        }
        public static byte[] getBytes(short v) {
            return java.nio.ByteBuffer.allocate(2).order(java.nio.ByteOrder.LITTLE_ENDIAN).putShort(v).array();
        }
        public static byte[] getBytes(double v) {
            return java.nio.ByteBuffer.allocate(8).order(java.nio.ByteOrder.LITTLE_ENDIAN).putDouble(v).array();
        }
        public static int toInt32(byte[] data, int startIndex) {
            return java.nio.ByteBuffer.wrap(data, startIndex, 4).order(java.nio.ByteOrder.LITTLE_ENDIAN).getInt();
        }
        public static long toInt64(byte[] data, int startIndex) {
            return java.nio.ByteBuffer.wrap(data, startIndex, 8).order(java.nio.ByteOrder.LITTLE_ENDIAN).getLong();
        }
        public static String toString(byte[] data) {
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < data.length; i++) {
                if (i > 0) sb.append('-');
                sb.append(String.format(Locale.ROOT, "%02X", data[i] & 0xFF));
            }
            return sb.toString();
        }
    }

    public static final class CsTimeSpan {
        private final long millis;
        public CsTimeSpan(long millis) { this.millis = millis; }
        public static CsTimeSpan fromSeconds(double s) { return new CsTimeSpan(Math.round(s * 1000.0)); }
        public static CsTimeSpan fromMilliseconds(double ms) { return new CsTimeSpan(Math.round(ms)); }
        public static CsTimeSpan fromMinutes(double m) { return new CsTimeSpan(Math.round(m * 60000.0)); }
        public static CsTimeSpan fromHours(double h) { return new CsTimeSpan(Math.round(h * 3600000.0)); }
        public static CsTimeSpan fromDays(double d) { return new CsTimeSpan(Math.round(d * 86400000.0)); }
        public double get_TotalSeconds() { return millis / 1000.0; }
        public double get_TotalMilliseconds() { return (double) millis; }
        public double get_TotalMinutes() { return millis / 60000.0; }
        public double get_TotalHours() { return millis / 3600000.0; }
        public double get_TotalDays() { return millis / 86400000.0; }
        public int get_Days() { return (int) (millis / 86400000L); }
        public int get_Hours() { return (int) ((millis / 3600000L) % 24L); }
        public int get_Minutes() { return (int) ((millis / 60000L) % 60L); }
        public int get_Seconds() { return (int) ((millis / 1000L) % 60L); }
        public CsTimeSpan add(CsTimeSpan other) { return new CsTimeSpan(this.millis + other.millis); }
        public CsTimeSpan subtract(CsTimeSpan other) { return new CsTimeSpan(this.millis - other.millis); }
        public long toMillis() { return millis; }
    }

    public static final class CsDateTime {
        private final java.time.LocalDateTime dt;
        public CsDateTime(java.time.LocalDateTime dt) { this.dt = dt; }
        public CsDateTime(int y, int m, int d) { this(java.time.LocalDateTime.of(y, m, d, 0, 0, 0)); }
        public CsDateTime(int y, int m, int d, int h, int min, int s) { this(java.time.LocalDateTime.of(y, m, d, h, min, s)); }
        public static CsDateTime parse(String s) {
            try { return new CsDateTime(java.time.LocalDateTime.parse(s)); }
            catch (Exception e) { return new CsDateTime(java.time.LocalDate.parse(s).atStartOfDay()); }
        }
        public int get_Year() { return dt.getYear(); }
        public int get_Month() { return dt.getMonthValue(); }
        public int get_Day() { return dt.getDayOfMonth(); }
        public int get_Hour() { return dt.getHour(); }
        public int get_Minute() { return dt.getMinute(); }
        public int get_Second() { return dt.getSecond(); }
        public CsDateTime addDays(double days) { return new CsDateTime(dt.plusSeconds(Math.round(days * 86400.0))); }
        public CsDateTime addHours(double hours) { return new CsDateTime(dt.plusSeconds(Math.round(hours * 3600.0))); }
        public CsDateTime addMinutes(double minutes) { return new CsDateTime(dt.plusSeconds(Math.round(minutes * 60.0))); }
        public CsDateTime addSeconds(double seconds) { return new CsDateTime(dt.plusSeconds(Math.round(seconds))); }
        public CsDateTime add(CsTimeSpan ts) { return new CsDateTime(dt.plusNanos(ts.toMillis() * 1_000_000L)); }
        public CsTimeSpan subtract(CsDateTime other) {
            return new CsTimeSpan(java.time.Duration.between(other.dt, this.dt).toMillis());
        }
        public String toString(String fmt) {
            String jfmt = fmt.replace("HH", "HH").replace("mm", "mm").replace("ss", "ss").replace("yyyy", "yyyy").replace("MM", "MM").replace("dd", "dd");
            return dt.format(java.time.format.DateTimeFormatter.ofPattern(jfmt, Locale.ROOT));
        }
        @Override public String toString() {
            return dt.format(java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss", Locale.ROOT));
        }
    }

    public static final class CsGuid {
        public static final CsGuid EMPTY = new CsGuid(new UUID(0L, 0L));
        private final UUID uuid;
        public CsGuid(UUID uuid) { this.uuid = uuid; }
        public static CsGuid parse(String s) { return new CsGuid(UUID.fromString(s.trim())); }
        public static CsGuid newGuid() { return new CsGuid(UUID.randomUUID()); }
        @Override public String toString() { return uuid.toString(); }
        @Override public boolean equals(Object o) { return (o instanceof CsGuid g) && uuid.equals(g.uuid); }
        @Override public int hashCode() { return uuid.hashCode(); }
    }

    public static final class CsPath {
        public static String combine(String... parts) {
            List<String> clean = new ArrayList<>();
            for (String p : parts) {
                if (p == null || p.isEmpty()) continue;
                String norm = p.replace('\\', '/');
                if (norm.startsWith("/")) clean.clear();
                clean.add(norm.replaceAll("/+$", ""));
            }
            return String.join("/", clean);
        }
        public static String getFileName(String p) {
            if (p == null) return null;
            String n = p.replace('\\', '/');
            int idx = n.lastIndexOf('/');
            return idx >= 0 ? n.substring(idx + 1) : n;
        }
        public static String getExtension(String p) {
            String fn = getFileName(p);
            if (fn == null) return null;
            int dot = fn.lastIndexOf('.');
            return dot >= 0 && dot < fn.length() - 1 ? fn.substring(dot) : "";
        }
        public static String getFileNameWithoutExtension(String p) {
            String fn = getFileName(p);
            if (fn == null) return null;
            int dot = fn.lastIndexOf('.');
            return dot >= 0 ? fn.substring(0, dot) : fn;
        }
        public static String getDirectoryName(String p) {
            if (p == null) return null;
            String n = p.replace('\\', '/');
            int idx = n.lastIndexOf('/');
            return idx < 0 ? "" : (idx == 0 ? "/" : n.substring(0, idx));
        }
        public static boolean hasExtension(String p) {
            return !getExtension(p).isEmpty();
        }
    }

    public static final class CsBigInt {
        public static java.math.BigInteger parse(String s) { return new java.math.BigInteger(s.trim()); }
        public static java.math.BigInteger pow(java.math.BigInteger b, int exp) { return b.pow(exp); }
        public static java.math.BigInteger abs(java.math.BigInteger b) { return b.abs(); }
        public static java.math.BigInteger gcd(java.math.BigInteger a, java.math.BigInteger b) { return a.gcd(b); }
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
