package umig.rt;

import java.util.*;
import java.util.function.*;
import java.util.stream.*;
import java.math.BigDecimal;
import java.math.MathContext;
import java.math.RoundingMode;

/**
 * Zero-dependency Java 17 runtime backing compiler-backed `umig csharp-java` translations.
 * Preserves C# Math.Round (ties-to-even), Math.Abs/idiv/irem overflow checks, Decimal,
 * LINQ, value-type ref/out, and loud exit-70 traps for unmapped BCL members.
 *
 * String, Enum, and DateTime support helpers adapt algorithms from twiglet/cs2j
 * (CS2JLibrary, Apache License 2.0). See THIRD_PARTY_NOTICES.md.
 */
public final class CsRuntime {
    public static final int TRAP_EXIT_CODE = 70;

    public static <T> T trap(String member) {
        System.err.println("TRAP: unmapped .NET BCL member: " + member);
        System.err.flush();
        System.exit(TRAP_EXIT_CODE);
        return null;
    }

    public static <T, R> R nullCond(T target, Function<T, R> fn) {
        return target == null ? null : fn.apply(target);
    }

    public enum CsMidpointRounding {
        ToEven, AwayFromZero, ToZero, ToNegativeInfinity, ToPositiveInfinity
    }

    public static final class CsStringSplitOptions {
        public static final int NONE = 0;
        public static final int REMOVE_EMPTY_ENTRIES = 1;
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
        public static BigDecimal abs(BigDecimal x) { return x.abs(); }

        public static double round(double x) {
            if (Double.isNaN(x) || Double.isInfinite(x)) return x;
            // C# default Math.Round uses MidpointRounding.ToEven (banker's rounding).
            return Math.rint(x);
        }
        public static double round(double x, int digits) {
            if (Double.isNaN(x) || Double.isInfinite(x)) return x;
            return BigDecimal.valueOf(x).setScale(digits, RoundingMode.HALF_EVEN).doubleValue();
        }
        private static RoundingMode toRoundingMode(CsMidpointRounding mode) {
            return switch (mode) {
                case ToEven -> RoundingMode.HALF_EVEN;
                case AwayFromZero -> RoundingMode.HALF_UP;
                case ToZero -> RoundingMode.DOWN;
                case ToNegativeInfinity -> RoundingMode.FLOOR;
                case ToPositiveInfinity -> RoundingMode.CEILING;
            };
        }
        public static double round(double x, CsMidpointRounding mode) {
            if (Double.isNaN(x) || Double.isInfinite(x) || x == 0.0) return x;
            double r = BigDecimal.valueOf(x).setScale(0, toRoundingMode(mode)).doubleValue();
            if (r == 0.0 && Math.copySign(1.0, x) < 0) return -0.0;
            return r;
        }
        public static double round(double x, int digits, CsMidpointRounding mode) {
            if (Double.isNaN(x) || Double.isInfinite(x) || x == 0.0) return x;
            double r = BigDecimal.valueOf(x).setScale(digits, toRoundingMode(mode)).doubleValue();
            if (r == 0.0 && Math.copySign(1.0, x) < 0) return -0.0;
            return r;
        }
        public static BigDecimal round(BigDecimal x) { return x.setScale(0, RoundingMode.HALF_EVEN); }
        public static BigDecimal round(BigDecimal x, int digits) { return x.setScale(digits, RoundingMode.HALF_EVEN); }
        public static BigDecimal round(BigDecimal x, CsMidpointRounding mode) { return x.setScale(0, toRoundingMode(mode)); }
        public static BigDecimal round(BigDecimal x, int digits, CsMidpointRounding mode) { return x.setScale(digits, toRoundingMode(mode)); }
        public static double floor(double x) { return Math.floor(x); }
        public static BigDecimal floor(BigDecimal x) { return x.setScale(0, RoundingMode.FLOOR); }
        public static double ceiling(double x) { return Math.ceil(x); }
        public static BigDecimal ceiling(BigDecimal x) { return x.setScale(0, RoundingMode.CEILING); }
        public static double truncate(double x) { return x < 0 ? Math.ceil(x) : Math.floor(x); }
        public static BigDecimal truncate(BigDecimal x) { return x.setScale(0, RoundingMode.DOWN); }
        public static double sqrt(double x) { return Math.sqrt(x); }
        public static double pow(double a, double b) { return Math.pow(a, b); }
        public static double sin(double x) { return Math.sin(x); }
        public static double cos(double x) { return Math.cos(x); }
        public static double tan(double x) { return Math.tan(x); }
        public static double asin(double x) { return Math.asin(x); }
        public static double acos(double x) { return Math.acos(x); }
        public static double atan(double x) { return Math.atan(x); }
        public static double atan2(double y, double x) { return Math.atan2(y, x); }
        public static double sinh(double x) { return Math.sinh(x); }
        public static double cosh(double x) { return Math.cosh(x); }
        public static double tanh(double x) { return Math.tanh(x); }
        public static double log(double x) { return Math.log(x); }
        public static double log(double x, double base) { return Math.log(x) / Math.log(base); }
        public static double log10(double x) { return Math.log10(x); }
        public static double exp(double x) { return Math.exp(x); }
        public static long bigMul(int a, int b) { return (long) a * (long) b; }
        public static int min(int a, int b) { return Math.min(a, b); }
        public static long min(long a, long b) { return Math.min(a, b); }
        public static double min(double a, double b) { return Math.min(a, b); }
        public static BigDecimal min(BigDecimal a, BigDecimal b) { return a.compareTo(b) <= 0 ? a : b; }
        public static int max(int a, int b) { return Math.max(a, b); }
        public static long max(long a, long b) { return Math.max(a, b); }
        public static double max(double a, double b) { return Math.max(a, b); }
        public static BigDecimal max(BigDecimal a, BigDecimal b) { return a.compareTo(b) >= 0 ? a : b; }
        public static int clamp(int v, int lo, int hi) { return Math.max(lo, Math.min(hi, v)); }
        public static long clamp(long v, long lo, long hi) { return Math.max(lo, Math.min(hi, v)); }
        public static double clamp(double v, double lo, double hi) { return Math.max(lo, Math.min(hi, v)); }
        public static int sign(int x) { return Integer.compare(x, 0); }
        public static int sign(long x) { return Long.compare(x, 0L); }
        public static int sign(double x) {
            if (Double.isNaN(x)) throw new ArithmeticException("Function does not accept floating point Not-a-Number values.");
            return x > 0 ? 1 : x < 0 ? -1 : 0;
        }
        public static int sign(BigDecimal x) { return x.signum(); }
    }

    public static final class CsDecimal {
        private static final MathContext MC = new MathContext(29, RoundingMode.HALF_EVEN);
        public static BigDecimal of(String s) { return new BigDecimal(s.trim()); }
        public static BigDecimal of(int v) { return BigDecimal.valueOf(v); }
        public static BigDecimal of(long v) { return BigDecimal.valueOf(v); }
        public static BigDecimal of(double v) { return BigDecimal.valueOf(v); }
        public static BigDecimal of(BigDecimal v) { return v; }
        public static BigDecimal add(BigDecimal a, BigDecimal b) { return a.add(b); }
        public static BigDecimal sub(BigDecimal a, BigDecimal b) { return a.subtract(b); }
        public static BigDecimal mul(BigDecimal a, BigDecimal b) { return a.multiply(b); }
        public static BigDecimal div(BigDecimal a, BigDecimal b) {
            if (b.signum() == 0) throw new CsDivideByZeroException();
            BigDecimal q = a.divide(b, MC);
            if (q.scale() > 28) q = q.setScale(28, RoundingMode.HALF_EVEN);   // decimal has no more places than that
            return q.stripTrailingZeros().scale() < 0 ? q.setScale(0) : q.stripTrailingZeros();
        }
        public static BigDecimal rem(BigDecimal a, BigDecimal b) {
            if (b.signum() == 0) throw new CsDivideByZeroException();
            return a.remainder(b);
        }
        public static BigDecimal neg(BigDecimal a) { return a.negate(); }
        public static int compare(BigDecimal a, BigDecimal b) { return a.compareTo(b); }
        public static boolean eq(BigDecimal a, BigDecimal b) { return a.compareTo(b) == 0; }
        public static BigDecimal parse(String s) {
            try { return new BigDecimal(s.trim()); }
            catch (NumberFormatException e) { throw new CsFormatException("Input string was not in a correct format."); }
        }
    }

    public static String str(Object x) {
        if (x == null) return "";
        if (x instanceof Boolean b) return b ? "True" : "False";
        if (x instanceof BigDecimal bd) return bd.toPlainString();
        if (x instanceof Float f) {
            if (Float.isNaN(f)) return "NaN";
            if (Float.isInfinite(f)) return f < 0 ? "-Infinity" : "Infinity";
            if (f == 0.0f) return 1 / f < 0 ? "-0" : "0";
            for (int p = Math.abs(f) < Float.MIN_NORMAL ? 1 : 6; ; p++) {
                BigDecimal v = new BigDecimal(f).round(new MathContext(p, RoundingMode.HALF_EVEN));
                if (p >= 9 || v.floatValue() == f) return shortest(v, 9);
            }
        }
        if (x instanceof Double d) {
            if (Double.isNaN(d)) return "NaN";
            if (Double.isInfinite(d)) return d < 0 ? "-Infinity" : "Infinity";
            if (d == 0.0) return 1 / d < 0 ? "-0" : "0";
            for (int p = Math.abs(d) < Double.MIN_NORMAL ? 1 : 15; ; p++) {
                BigDecimal v = new BigDecimal(d).round(new MathContext(p, RoundingMode.HALF_EVEN));
                if (p >= 17 || v.doubleValue() == d) return shortest(v, 17);
            }
        }
        return x.toString();
    }

    /** The digits of v as .NET 8 writes them: 0.0001 and 1E-05, 10000000000000000 and 1E+17 (for a float, 1E+09). */
    private static String shortest(BigDecimal v, int digitsBeforeExponent) {
        v = v.stripTrailingZeros();
        int digits = v.precision(), exponent = digits - v.scale() - 1;
        if (exponent > -5 && exponent < digitsBeforeExponent) return v.toPlainString();
        String all = v.unscaledValue().abs().toString();
        return (v.signum() < 0 ? "-" : "") + all.charAt(0) + (digits > 1 ? "." + all.substring(1) : "")
            + (exponent < 0 ? "E-" : "E+") + (Math.abs(exponent) < 10 ? "0" : "") + Math.abs(exponent);
    }

    /**
     * n with a fixed number of decimals, for the standard formats F, N and P. .NET Core rounds the exact value of a double
     * or float with halves to even, and a decimal with halves away from zero.
     */
    private static String fixed(Number n, int decimals, boolean grouped) {
        boolean binary = n instanceof Double || n instanceof Float;
        return fixed(n, binary ? new BigDecimal(n.doubleValue()) : new BigDecimal(n.toString()), decimals, grouped, binary ? RoundingMode.HALF_EVEN : RoundingMode.HALF_UP);
    }

    /** The same for a custom format such as 0.00, which starts from the 15 digits of a double (7 of a float) and rounds halves away from zero. */
    private static String custom(Number n, int decimals, boolean grouped) {
        BigDecimal v = n instanceof Double || n instanceof Float
            ? new BigDecimal(n.doubleValue()).round(new MathContext(n instanceof Float ? 7 : 15, RoundingMode.HALF_EVEN)) : new BigDecimal(n.toString());
        return fixed(n, v, decimals, grouped, RoundingMode.HALF_UP);
    }

    private static String fixed(Number n, BigDecimal exact, int decimals, boolean grouped, RoundingMode mode) {
        BigDecimal v = exact.setScale(decimals, mode);
        String s = grouped ? String.format(Locale.ROOT, "%,." + decimals + "f", v) : v.toPlainString();
        return v.signum() == 0 && (n instanceof Double || n instanceof Float) && 1 / n.doubleValue() < 0 ? "-" + s : s;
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
                String[] idxAlign = parts[0].split(",", 2);
                int idx = Integer.parseInt(idxAlign[0].trim());
                int align = idxAlign.length == 2 ? Integer.parseInt(idxAlign[1].trim()) : 0;
                Object val = idx < args.length ? args[idx] : null;
                String piece;
                if (parts.length == 2 && val instanceof Number n) {
                    String spec = parts[1].trim();
                    if (!(val instanceof BigDecimal) && !Double.isFinite(n.doubleValue())) {
                        piece = str(val);
                    } else if (spec.startsWith("F") || spec.startsWith("f")) {
                        piece = fixed(n, spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 2, false);
                    } else if (spec.startsWith("N") || spec.startsWith("n")) {
                        piece = fixed(n, spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 2, true);
                    } else if (spec.matches("(#,##)?0(\\.0+)?")) {
                        piece = custom(n, spec.contains(".") ? spec.length() - spec.indexOf('.') - 1 : 0, spec.startsWith("#"));
                    } else if (spec.startsWith("P") || spec.startsWith("p")) {
                        int d = spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 2;
                        boolean binary = n instanceof Double || n instanceof Float;
                        BigDecimal part = binary ? new BigDecimal(n.doubleValue()) : new BigDecimal(n.toString());
                        piece = fixed(n, part.movePointRight(2), d, true, binary ? RoundingMode.HALF_EVEN : RoundingMode.HALF_UP) + " %";
                    } else if ((spec.startsWith("D") || spec.startsWith("d")) && !(n instanceof Double || n instanceof Float || n instanceof BigDecimal)) {
                        int w = spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 0;
                        String signed = n.toString();
                        String digits = signed.startsWith("-") ? signed.substring(1) : signed;
                        String padded = w > digits.length() ? "0".repeat(w - digits.length()) + digits : digits;
                        piece = signed.startsWith("-") ? "-" + padded : padded;
                    } else if (spec.startsWith("X") || spec.startsWith("x")) {
                        String w = spec.length() > 1 ? "0" + spec.substring(1) : "";
                        piece = String.format(Locale.ROOT, "%" + w + spec.charAt(0), val);
                    } else if (spec.startsWith("E") || spec.startsWith("e")) {
                        int d = spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 6;
                        BigDecimal all = n instanceof Double || n instanceof Float ? new BigDecimal(n.doubleValue()) : new BigDecimal(n.toString());
                        all = all.round(new MathContext(d + 1, n instanceof Double || n instanceof Float ? RoundingMode.HALF_EVEN : RoundingMode.HALF_UP));
                        piece = String.format(Locale.ROOT, "%." + d + spec.charAt(0), all);
                        if (all.signum() == 0 && !(n instanceof BigDecimal) && 1 / n.doubleValue() < 0) piece = "-" + piece;
                        int exponent = piece.length() - 2;
                        if (piece.charAt(exponent - 1) == '+' || piece.charAt(exponent - 1) == '-') {
                            piece = piece.substring(0, exponent) + "0" + piece.substring(exponent);  // C# writes three digits
                        }
                    } else if (spec.isEmpty() || spec.equalsIgnoreCase("G") || spec.equalsIgnoreCase("R")) {
                        piece = str(val);
                    } else {
                        piece = CsRuntime.<String>trap("format string " + spec);
                    }
                } else if (parts.length == 2 && val != null && !(val instanceof String) && !parts[1].isBlank()) {
                    piece = CsRuntime.<String>trap("format string " + parts[1] + " of a " + val.getClass().getSimpleName());
                } else {
                    piece = str(val);
                }
                if (align != 0) {
                    int width = Math.abs(align);
                    if (piece.length() < width) {
                        String pad = " ".repeat(width - piece.length());
                        piece = align > 0 ? pad + piece : piece + pad;
                    }
                }
                out.append(piece);
                i = end + 1;
            } else if (c == '}' && i + 1 < fmt.length() && fmt.charAt(i + 1) == '}') {
                out.append('}'); i += 2;
            } else {
                out.append(c); i++;
            }
        }
        return out.toString();
    }

    public static String formatInt(int value, String spec) {
        return spec == null || spec.isEmpty() ? Integer.toString(value) : format("{0:" + spec + "}", value);
    }

    public static String formatLong(long value, String spec) {
        return spec == null || spec.isEmpty() ? Long.toString(value) : format("{0:" + spec + "}", value);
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
    public static String strJoin(String sep, int[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, long[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, double[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, float[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, char[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, boolean[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, byte[] items) { return joinArray(sep, items); }
    public static String strJoin(String sep, short[] items) { return joinArray(sep, items); }
    private static String joinArray(String sep, Object array) {
        StringJoiner j = new StringJoiner(sep);
        for (int i = 0; i < java.lang.reflect.Array.getLength(array); i++) j.add(str(java.lang.reflect.Array.get(array, i)));
        return j.toString();
    }
    public static String strJoin(String sep, Object[] items) {
        StringJoiner j = new StringJoiner(sep);
        for (Object item : items) j.add(str(item));
        return j.toString();
    }
    /** What char.IsWhiteSpace accepts. */
    private static final char[] NET_WSCHARS = "\t\n\u000B\f\r \u0085\u00A0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200A\u2028\u2029\u202F\u205F\u3000".toCharArray();
    public static boolean isWhiteSpace(char c) { return isCharIn(c, NET_WSCHARS); }
    private static boolean isCharIn(char c, char[] cs) {
        for (char f : cs) if (f == c) return true;
        return false;
    }
    public static String strTrim(String in) { return strTrim(in, NET_WSCHARS, true, true); }
    public static String strTrim(String in, char... filters) { return strTrim(in, (filters == null || filters.length == 0) ? NET_WSCHARS : filters, true, true); }
    public static String strTrimStart(String in, char... filters) { return strTrim(in, (filters == null || filters.length == 0) ? NET_WSCHARS : filters, true, false); }
    public static String strTrimEnd(String in, char... filters) { return strTrim(in, (filters == null || filters.length == 0) ? NET_WSCHARS : filters, false, true); }
    public static String strTrim(String in, char[] filters, boolean trimStart, boolean trimEnd) {
        if (in == null) return null;
        int first = 0, last = in.length();
        if (trimStart) while (first < last && isCharIn(in.charAt(first), filters)) first++;
        if (trimEnd) while (last > first && isCharIn(in.charAt(last - 1), filters)) last--;
        return in.substring(first, last);
    }
    public static String strPadLeft(String in, int totalWidth) { return strPadLeft(in, totalWidth, ' '); }
    public static String strPadLeft(String in, int totalWidth, char padChar) {
        if (in.length() >= totalWidth) return in;
        char[] p = new char[totalWidth - in.length()];
        Arrays.fill(p, padChar);
        return new String(p) + in;
    }
    public static String strPadRight(String in, int totalWidth) { return strPadRight(in, totalWidth, ' '); }
    public static String strPadRight(String in, int totalWidth, char padChar) {
        if (in.length() >= totalWidth) return in;
        char[] p = new char[totalWidth - in.length()];
        Arrays.fill(p, padChar);
        return in + new String(p);
    }
    /** string.CompareOrdinal, or with ignoreCase StringComparison.OrdinalIgnoreCase. */
    public static int strCompare(String s1, String s2) { return strCompare(s1, s2, false); }
    public static int strCompare(String s1, String s2, boolean ignoreCase) {
        if (s1 == null) return s2 == null ? 0 : -1;
        if (s2 == null) return 1;
        return ignoreCase ? strToUpperInvariant(s1).compareTo(strToUpperInvariant(s2)) : s1.compareTo(s2);
    }
    public static boolean strEquals(String a, String b, boolean ignoreCase) { return a == b || a != null && b != null && strCompare(a, b, ignoreCase) == 0; }
    private static String cased(String s, boolean ignoreCase) { return ignoreCase ? strToUpperInvariant(s) : s; }
    public static boolean strStartsWith(String s, String part, boolean ignoreCase) { return cased(s, ignoreCase).startsWith(cased(part, ignoreCase)); }
    public static boolean strEndsWith(String s, String part, boolean ignoreCase) { return cased(s, ignoreCase).endsWith(cased(part, ignoreCase)); }
    public static boolean strContains(String s, String part, boolean ignoreCase) { return cased(s, ignoreCase).contains(cased(part, ignoreCase)); }
    public static int strIndexOf(String s, String part, boolean ignoreCase) { return cased(s, ignoreCase).indexOf(cased(part, ignoreCase)); }
    public static int strIndexOf(String s, String part, int start, boolean ignoreCase) { return cased(s, ignoreCase).indexOf(cased(part, ignoreCase), start); }

    /**
     * string.Compare and every default order of strings follow the culture: a before B, and a before A.
     * That is reproduced for letters and digits of ASCII. Where the order of two symbols decides, the program stops.
     */
    public static int strCompareCulture(String a, String b) { return strCompareCulture(a, b, false); }
    public static int strCompareCulture(String a, String b, boolean ignoreCase) {
        if (a == null || b == null) return a == b ? 0 : a == null ? -1 : 1;
        if (a.equals(b)) return 0;
        int byCase = 0, common = Math.min(a.length(), b.length());
        for (int i = 0; i < common; i++) {
            char x = a.charAt(i), y = b.charAt(i);
            if (x == y) continue;
            int kx = rank(x), ky = rank(y);
            if (kx < 0 || ky < 0 || kx == 0 && ky == 0) return CsRuntime.<Integer>trap("culture-sensitive comparison of \"" + a + "\" and \"" + b + "\"");
            if (kx != ky) return kx < ky ? -1 : 1;
            if (byCase == 0) byCase = x > y ? -1 : 1;
        }
        if (a.length() != b.length()) return a.length() < b.length() ? -1 : 1;
        return ignoreCase ? 0 : byCase;
    }
    /** Symbols come before digits and digits before letters. Hyphens and apostrophes have rules of their own. */
    private static int rank(char c) {
        if (c >= '0' && c <= '9') return 1 + c - '0';
        if (c >= 'a' && c <= 'z') return 11 + c - 'a';
        if (c >= 'A' && c <= 'Z') return 11 + c - 'A';
        return c < ' ' || c > '~' || c == '-' || c == '\'' ? -1 : 0;
    }

    /** A ulong is kept in a long. This is its value, for text and for conversions to floating point. */
    public static java.math.BigInteger unsigned(long bits) { return new java.math.BigInteger(Long.toUnsignedString(bits)); }

    /** Comparer&lt;T&gt;.Default. */
    @SuppressWarnings("unchecked")
    public static <T> int compareDefault(T a, T b) {
        if (a == null || b == null) return a == b ? 0 : a == null ? -1 : 1;
        if (a instanceof String x && b instanceof String y) return strCompareCulture(x, y);
        if (a instanceof Double x && b instanceof Double y) return x.isNaN() || y.isNaN() ? Boolean.compare(!x.isNaN(), !y.isNaN()) : x < y ? -1 : x > y ? 1 : 0;
        if (a instanceof Float x && b instanceof Float y) return x.isNaN() || y.isNaN() ? Boolean.compare(!x.isNaN(), !y.isNaN()) : x < y ? -1 : x > y ? 1 : 0;
        return ((Comparable<Object>) a).compareTo(b);
    }
    public static <T> Comparator<T> defaultOrder() { return CsRuntime::compareDefault; }

    public static String strReplace(String s, String from, String to) {
        if (from == null) throw new CsArgumentNullException("oldValue");
        if (from.isEmpty()) throw new CsArgumentException("String cannot be of zero length. (Parameter 'oldValue')");
        return s.replace(from, to == null ? "" : to);
    }
    public static String strRemove(String s, int start) { return s.substring(0, start); }
    public static String strRemove(String s, int start, int count) { return s.substring(0, start) + s.substring(start + count); }
    public static String strInsert(String s, int start, String value) { return s.substring(0, start) + value + s.substring(start); }
    /** Every overload of string.Split. No separator means white space, count limits the parts and leaves the rest in the last one. */
    public static String[] strSplit(String s, char[] seps, int count, int options) {
        char[] by = seps == null || seps.length == 0 ? NET_WSCHARS : seps;
        String[] texts = new String[by.length];
        for (int i = 0; i < by.length; i++) texts[i] = String.valueOf(by[i]);
        return strSplit(s, texts, count, options);
    }
    public static String[] strSplit(String s, String[] seps, int count, int options) {
        if (seps == null || seps.length == 0) return strSplit(s, (char[]) null, count, options);
        boolean omit = options == CsStringSplitOptions.REMOVE_EMPTY_ENTRIES;
        if (count < 0) throw new CsArgumentOutOfRangeException("count");
        List<String> out = new ArrayList<>();
        int at = 0, i = 0;
        while (count > 0 && i < s.length()) {
            if (out.size() == count - 1 && !(omit && at == i && out.size() > 0)) break;
            int length = 0;
            for (String sep : seps) if (sep != null && !sep.isEmpty() && s.startsWith(sep, i)) { length = sep.length(); break; }
            if (length == 0) {
                if (out.size() == count - 1) break;
                i++;
                continue;
            }
            if (!omit || i > at) out.add(s.substring(at, i));
            at = i += length;
        }
        if (count > 0 && (!omit || at < s.length())) out.add(s.substring(at));
        return out.toArray(new String[0]);
    }
    public static String strSubstring(String s, int start, int length) {
        return s.substring(start, start + length);
    }
    public static boolean strIsNullOrEmpty(String s) { return s == null || s.isEmpty(); }
    public static boolean strIsNullOrWhiteSpace(String s) { return s == null || strTrim(s).isEmpty(); }
    public static String strToUpperInvariant(String s) {
        if (s == null) return null;
        StringBuilder sb = new StringBuilder(s.length());
        for (int i = 0; i < s.length(); ) {
            int cp = s.codePointAt(i);
            // .NET ToUpperInvariant applies simple 1-to-1 casing (Character.toUpperCase),
            // not full SpecialCasing expansion (so 'ß' stays 'ß' instead of "SS").
            sb.appendCodePoint(Character.toUpperCase(cp));
            i += Character.charCount(cp);
        }
        return sb.toString();
    }
    public static String strToLowerInvariant(String s) {
        if (s == null) return null;
        StringBuilder sb = new StringBuilder(s.length());
        for (int i = 0; i < s.length(); ) {
            int cp = s.codePointAt(i);
            sb.appendCodePoint(Character.toLowerCase(cp));
            i += Character.charCount(cp);
        }
        return sb.toString();
    }

    public static final class CsEnum {
        // Adapted from twiglet/cs2j EnumSupport.java (Apache-2.0)
        public static boolean isDefined(Class<?> e, int v) {
            Object[] cs = e.getEnumConstants();
            return cs != null && v >= 0 && v < cs.length;
        }
        public static <E extends Enum<E>> E parse(Class<E> e, String name) { return parse(e, name, false); }
        public static <E extends Enum<E>> E parse(Class<E> e, String name, boolean ignoreCase) {
            if (!ignoreCase) return Enum.valueOf(e, name);
            for (E val : e.getEnumConstants()) {
                if (val.name().equalsIgnoreCase(name)) return val;
            }
            throw new CsArgumentException("Requested value '" + name + "' was not found.");
        }
        public static String[] getNames(Class<?> e) {
            Object[] cs = e.getEnumConstants();
            String[] names = new String[cs.length];
            for (int i = 0; i < cs.length; i++) names[i] = ((Enum<?>) cs[i]).name();
            return names;
        }
    }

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
    public static boolean tryParseLong(String s, CsRef<Long> out) {
        try { out.value = Long.parseLong(s.trim()); return true; }
        catch (Exception e) { out.value = 0L; return false; }
    }
    public static boolean tryParseDouble(String s, CsRef<Double> out) {
        try { out.value = Double.parseDouble(s.trim()); return true; }
        catch (Exception e) { out.value = 0.0; return false; }
    }
    public static boolean tryParseBool(String s, CsRef<Boolean> out) {
        if (s == null) { out.value = false; return false; }
        String t = s.trim();
        if (t.equalsIgnoreCase("true")) { out.value = true; return true; }
        if (t.equalsIgnoreCase("false")) { out.value = false; return true; }
        out.value = false; return false;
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

        public static <T, K> List<T> orderBy(Iterable<T> src, Function<T, K> key) {
            return toListRaw(src).stream().sorted(Comparator.comparing(key, CsRuntime.<K>defaultOrder())).collect(Collectors.toCollection(ArrayList::new));
        }
        public static <T, K> List<T> orderByDescending(Iterable<T> src, Function<T, K> key) {
            return toListRaw(src).stream().sorted(Comparator.comparing(key, CsRuntime.<K>defaultOrder()).reversed()).collect(Collectors.toCollection(ArrayList::new));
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
        public static <T> boolean contains(Iterable<T> src, T item) {
            for (T x : src) if (Objects.equals(x, item)) return true;
            return false;
        }
        public static <T> Set<T> toHashSet(Iterable<T> src) {
            return new LinkedHashSet<>(toListRaw(src));
        }
        public static <T> List<T> defaultIfEmpty(Iterable<T> src, T fallback) {
            List<T> l = toListRaw(src);
            if (!l.isEmpty()) return new ArrayList<>(l);
            List<T> out = new ArrayList<>(1);
            out.add(fallback);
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
            // Standard ISO/UTC specifiers adapted from twiglet/cs2j DateTimeSupport.java (Apache-2.0)
            String jfmt;
            if ("s".equals(fmt)) jfmt = "yyyy-MM-dd'T'HH:mm:ss";
            else if ("u".equals(fmt)) jfmt = "yyyy-MM-dd HH:mm:ss'Z'";
            else if ("o".equals(fmt) || "O".equals(fmt)) jfmt = "yyyy-MM-dd'T'HH:mm:ss.SSSSSSS";
            else jfmt = fmt.replace("tt", "a");
            return dt.format(java.time.format.DateTimeFormatter.ofPattern(jfmt, Locale.ROOT));
        }
        public String get_DayOfWeek() {
            String n = dt.getDayOfWeek().name();
            return n.charAt(0) + n.substring(1).toLowerCase(Locale.ROOT);
        }
        public static boolean isLeapYear(int year) { return java.time.Year.isLeap(year); }
        public static int daysInMonth(int year, int month) { return java.time.YearMonth.of(year, month).lengthOfMonth(); }
        public static int compare(CsDateTime a, CsDateTime b) { return a.dt.compareTo(b.dt); }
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

    public static <T> void listAddRange(List<T> list, Iterable<T> items) {
        for (T x : items) list.add(x);
    }

    public static <T> void setUnionWith(Set<T> set, Iterable<T> other) {
        for (T x : other) set.add(x);
    }

    public static <T> void setIntersectWith(Set<T> set, Iterable<T> other) {
        Set<T> keep = new HashSet<>();
        for (T x : other) keep.add(x);
        set.retainAll(keep);
    }

    public static <T> void setExceptWith(Set<T> set, Iterable<T> other) {
        for (T x : other) set.remove(x);
    }

    public static int idiv(int a, int b) {
        if (b == 0) throw new CsDivideByZeroException();
        if (a == Integer.MIN_VALUE && b == -1) throw new CsOverflowException();
        return a / b;
    }
    public static long idiv(long a, long b) {
        if (b == 0L) throw new CsDivideByZeroException();
        if (a == Long.MIN_VALUE && b == -1L) throw new CsOverflowException();
        return a / b;
    }
    public static int irem(int a, int b) {
        if (b == 0) throw new CsDivideByZeroException();
        if (a == Integer.MIN_VALUE && b == -1) throw new CsOverflowException();
        return a % b;
    }
    public static long irem(long a, long b) {
        if (b == 0L) throw new CsDivideByZeroException();
        if (a == Long.MIN_VALUE && b == -1L) throw new CsOverflowException();
        return a % b;
    }
}
