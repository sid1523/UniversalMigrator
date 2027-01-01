package umig.rt;

import java.util.*;
import java.util.function.*;
import java.util.stream.*;
import java.math.BigDecimal;
import java.math.BigInteger;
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
    /** The .NET whose texts and formats this file follows; the translator writes 11 when it runs on that one. */
    static final int NET = 8;

    public static <T> T trap(String member) {
        System.err.println("TRAP: unmapped .NET BCL member: " + member);
        System.err.flush();
        System.exit(TRAP_EXIT_CODE);
        return null;
    }

    public static <T, R> R nullCond(T target, Function<T, R> fn) {
        return target == null ? null : fn.apply(target);
    }

    public static <T> void ifSome(T target, Consumer<T> action) {
        if (target != null) action.accept(target);
    }
    /** ``a += b`` on delegates: calls both in order. */
    public static Runnable combine(Runnable a, Runnable b) { return a == null ? b : b == null ? a : () -> { a.run(); b.run(); }; }
    public static <T> Consumer<T> combine(Consumer<T> a, Consumer<T> b) { return a == null ? b : b == null ? a : a.andThen(b); }
    public static <T, U> BiConsumer<T, U> combine(BiConsumer<T, U> a, BiConsumer<T, U> b) { return a == null ? b : b == null ? a : a.andThen(b); }
    public static boolean sameNumber(Number a, Number b) {
        return a == null || b == null ? a == b : a.doubleValue() == b.doubleValue();
    }
    /** The text of a record: Point { X = 1, Y = 2 }. */
    public static String shown(String name, String members) { return name + " { " + members + (members.isEmpty() ? "}" : " }"); }
    public static String joined(String a, String b) { return a.isEmpty() || b.isEmpty() ? a + b : a + ", " + b; }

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

    /** An exception of .NET. Without a message it has the one .NET gives its class. */
    public static class CsException extends RuntimeException {
        public CsException() { super(); }
        public CsException(String msg) { super(msg); }
        public CsException(String msg, Throwable cause) { super(msg, cause); }
        protected String standard() { return "Exception of type '" + dotnetName(getClass()) + "' was thrown."; }
        @Override public String getMessage() { return super.getMessage() != null ? super.getMessage() : standard(); }
        public String get_Message() { return getMessage(); }
        public CsException get_InnerException() { return getCause() == null ? null : caught(getCause()); }
    }
    public static class CsSystemException extends CsException {
        public CsSystemException() { super(); }
        public CsSystemException(String msg) { super(msg); }
        public CsSystemException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "System error."; }
    }
    public static class CsApplicationException extends CsException {
        public CsApplicationException() { super(); }
        public CsApplicationException(String msg) { super(msg); }
        public CsApplicationException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Error in the application."; }
    }
    public static class CsInvalidOperationException extends CsSystemException {
        public CsInvalidOperationException() { super(); }
        public CsInvalidOperationException(String msg) { super(msg); }
        public CsInvalidOperationException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Operation is not valid due to the current state of the object."; }
    }
    public static class CsKeyNotFoundException extends CsSystemException {
        public CsKeyNotFoundException() { super(); }
        public CsKeyNotFoundException(String msg) { super(msg); }
        public CsKeyNotFoundException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "The given key was not present in the dictionary."; }
    }
    public static class CsArithmeticException extends CsSystemException {
        public CsArithmeticException() { super(); }
        public CsArithmeticException(String msg) { super(msg); }
        public CsArithmeticException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Overflow or underflow in the arithmetic operation."; }
    }
    public static class CsOverflowException extends CsArithmeticException {
        public CsOverflowException() { super(); }
        public CsOverflowException(String msg) { super(msg); }
        public CsOverflowException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Arithmetic operation resulted in an overflow."; }
    }
    public static class CsDivideByZeroException extends CsArithmeticException {
        public CsDivideByZeroException() { super(); }
        public CsDivideByZeroException(String msg) { super(msg); }
        public CsDivideByZeroException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Attempted to divide by zero."; }
    }
    public static class CsFormatException extends CsSystemException {
        public CsFormatException() { super(); }
        public CsFormatException(String msg) { super(msg); }
        public CsFormatException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "One of the identified items was in an invalid format."; }
    }
    public static class CsNotSupportedException extends CsSystemException {
        public CsNotSupportedException() { super(); }
        public CsNotSupportedException(String msg) { super(msg); }
        public CsNotSupportedException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Specified method is not supported."; }
    }
    public static class CsNotImplementedException extends CsSystemException {
        public CsNotImplementedException() { super(); }
        public CsNotImplementedException(String msg) { super(msg); }
        public CsNotImplementedException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "The method or operation is not implemented."; }
    }
    public static class CsIndexOutOfRangeException extends CsSystemException {
        public CsIndexOutOfRangeException() { super(); }
        public CsIndexOutOfRangeException(String msg) { super(msg); }
        public CsIndexOutOfRangeException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Index was outside the bounds of the array."; }
    }
    public static class CsNullReferenceException extends CsSystemException {
        public CsNullReferenceException() { super(); }
        public CsNullReferenceException(String msg) { super(msg); }
        public CsNullReferenceException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Object reference not set to an instance of an object."; }
    }
    public static class CsInvalidCastException extends CsSystemException {
        public CsInvalidCastException() { super(); }
        public CsInvalidCastException(String msg) { super(msg); }
        public CsInvalidCastException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Specified cast is not valid."; }
    }
    private static String about(String msg, String parameter) {
        return parameter == null || parameter.isEmpty() ? msg : msg + " (Parameter '" + parameter + "')";
    }
    public static class CsArgumentException extends CsSystemException {
        public CsArgumentException() { super(); }
        public CsArgumentException(String msg) { super(msg); }
        public CsArgumentException(String msg, String parameter) { super(about(msg, parameter)); }
        public CsArgumentException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "Value does not fall within the expected range."; }
        public String get_ParamName() {
            java.util.regex.Matcher m = java.util.regex.Pattern.compile(".*\\(Parameter '([^']*)'\\)(\\R.*)?", java.util.regex.Pattern.DOTALL).matcher(String.valueOf(getMessage()));
            return m.matches() ? m.group(1) : null;
        }
    }
    public static class CsArgumentNullException extends CsArgumentException {
        public CsArgumentNullException() { super("Value cannot be null."); }
        public CsArgumentNullException(String parameter) { super("Value cannot be null.", parameter); }
        public CsArgumentNullException(String parameter, String msg) { super(msg, parameter); }
    }
    public static class CsArgumentOutOfRangeException extends CsArgumentException {
        public CsArgumentOutOfRangeException() { super("Specified argument was out of the range of valid values."); }
        public CsArgumentOutOfRangeException(String parameter) { super("Specified argument was out of the range of valid values.", parameter); }
        public CsArgumentOutOfRangeException(String parameter, String msg) { super(msg, parameter); }
        public CsArgumentOutOfRangeException(String parameter, Object actual, String msg) {
            super(about(msg, parameter) + (actual == null ? "" : System.lineSeparator() + "Actual value was " + str(actual) + "."));
        }
    }

    static {   // a program that ends with an exception of the JVM reports the one .NET would have
        Thread.setDefaultUncaughtExceptionHandler((thread, e) -> {
            System.out.flush();
            System.err.println("Exception in thread \"" + thread.getName() + "\" " + (e instanceof RuntimeException ? caught(e) : e));
        });
    }

    /** The .NET exception for one that Java code raised by itself. */
    public static CsException caught(Throwable e) {
        if (e instanceof CsException known) return known;
        if (e instanceof ArrayIndexOutOfBoundsException || e instanceof StringIndexOutOfBoundsException) return new CsIndexOutOfRangeException();
        if (e instanceof IndexOutOfBoundsException)
            return new CsArgumentOutOfRangeException("index", "Index was out of range. Must be non-negative and less than the size of the collection.");
        if (e instanceof NullPointerException) return new CsNullReferenceException();
        if (e instanceof ClassCastException) {
            var m = java.util.regex.Pattern.compile("class (\\S+) cannot be cast to class (\\S+).*", java.util.regex.Pattern.DOTALL).matcher(String.valueOf(e.getMessage()));
            return m.matches() ? new CsInvalidCastException("Unable to cast object of type '" + dotnetName(m.group(1)) + "' to type '" + dotnetName(m.group(2)) + "'.")
                : new CsInvalidCastException();
        }
        if (e instanceof NegativeArraySizeException) return new CsOverflowException();
        if (e instanceof ArithmeticException) return "/ by zero".equals(e.getMessage()) ? new CsDivideByZeroException() : new CsOverflowException();
        if (e instanceof ConcurrentModificationException)
            return new CsInvalidOperationException("Collection was modified; enumeration operation may not execute.");
        return new CsException(e.toString(), e);
    }
    /** ``throw`` where C# wants a value. */
    public static <T> T raise(RuntimeException e) { throw e; }

    static String dotnetName(Class<?> type) { return dotnetName(type.getName()); }
    private static String dotnetName(String type) {
        switch (type) {
            case "java.lang.String": return "System.String";
            case "java.lang.Integer": return "System.Int32";
            case "java.lang.Long": return "System.Int64";
            case "java.lang.Double": return "System.Double";
            case "java.lang.Float": return "System.Single";
            case "java.lang.Boolean": return "System.Boolean";
            case "java.lang.Character": return "System.Char";
            case "java.lang.Short": return "System.Int16";
            case "java.lang.Byte": return "System.SByte";
            case "java.math.BigDecimal": return "System.Decimal";
        }
        if (type.equals("umig.rt.CsRuntime$CsTaskCanceledException")) return "System.Threading.Tasks.TaskCanceledException";
        if (type.equals("umig.rt.CsRuntime$CsSemaphoreFullException")) return "System.Threading.SemaphoreFullException";
        if (type.equals("umig.rt.CsRuntime$CsKeyNotFoundException")) return "System.Collections.Generic.KeyNotFoundException";
        if (type.startsWith("umig.rt.CsRuntime$Cs")) return "System." + type.substring("umig.rt.CsRuntime$Cs".length());
        return type.replace('$', '+');
    }
    /** ``x.GetType().Name`` of a class of the program or an exception. */
    public static String typeName(Object x) {
        String name = dotnetName(x.getClass());
        return name.substring(Math.max(name.lastIndexOf('.'), name.lastIndexOf('+')) + 1);
    }

    /** An enum of the program with the numbers it gives its members. */
    public interface CsValued { long enumValue(); }
    public static <E extends Enum<E> & CsValued> E enumOf(Class<E> type, long value) {
        for (E e : type.getEnumConstants()) if (e.enumValue() == value) return e;
        return trap("the value " + value + " of enum " + type.getSimpleName() + ", which has no member with it");
    }

    public static <T> T[] fill(T[] array, Supplier<T> value) {
        for (int i = 0; i < array.length; i++) array[i] = value.get();
        return array;
    }
    /** Keeps v and holds: a step inside a condition. */
    public static boolean yes(Object v) { return true; }
    public static <T> T noMatch(Object v) {
        throw new CsInvalidOperationException("Non-exhaustive switch expression failed to match its input.");
    }

    public static int addChecked(int a, int b) { return Math.addExact(a, b); }
    public static long addChecked(long a, long b) { return Math.addExact(a, b); }
    public static int subChecked(int a, int b) { return Math.subtractExact(a, b); }
    public static long subChecked(long a, long b) { return Math.subtractExact(a, b); }
    public static int mulChecked(int a, int b) { return Math.multiplyExact(a, b); }
    public static long mulChecked(long a, long b) { return Math.multiplyExact(a, b); }
    public static long inRange(long v, long low, long high) { if (v < low || v > high) throw new CsOverflowException(); return v; }

    // s[1..^1], s[^1]: a negative-less end is counted from the start, `fromEnd` ones from the length.
    private static int at(int i, boolean fromEnd, int length) { return fromEnd ? length - i : i; }
    private static void span(int from, int to, int length) {
        if (from < 0 || from > length) throw new CsArgumentOutOfRangeException("startIndex", "Index was out of range. Must be non-negative and less than or equal to the size of the collection.");
        if (to < from || to > length) throw new CsArgumentOutOfRangeException("length");
    }
    public static String slice(String s, int a, boolean ae, int b, boolean be) { int f = at(a, ae, s.length()), t = at(b, be, s.length()); span(f, t, s.length()); return s.substring(f, t); }
    public static int[] slice(int[] s, int a, boolean ae, int b, boolean be) { int f = at(a, ae, s.length), t = at(b, be, s.length); span(f, t, s.length); return Arrays.copyOfRange(s, f, t); }
    public static long[] slice(long[] s, int a, boolean ae, int b, boolean be) { int f = at(a, ae, s.length), t = at(b, be, s.length); span(f, t, s.length); return Arrays.copyOfRange(s, f, t); }
    public static double[] slice(double[] s, int a, boolean ae, int b, boolean be) { int f = at(a, ae, s.length), t = at(b, be, s.length); span(f, t, s.length); return Arrays.copyOfRange(s, f, t); }
    public static char[] slice(char[] s, int a, boolean ae, int b, boolean be) { int f = at(a, ae, s.length), t = at(b, be, s.length); span(f, t, s.length); return Arrays.copyOfRange(s, f, t); }
    public static <T> T[] slice(T[] s, int a, boolean ae, int b, boolean be) { int f = at(a, ae, s.length), t = at(b, be, s.length); span(f, t, s.length); return Arrays.copyOfRange(s, f, t); }
    public static char last(String s, int n) { return s.charAt(s.length() - n); }
    public static int last(int[] s, int n) { return s[s.length - n]; }
    public static long last(long[] s, int n) { return s[s.length - n]; }
    public static double last(double[] s, int n) { return s[s.length - n]; }
    public static char last(char[] s, int n) { return s[s.length - n]; }
    public static <T> T last(T[] s, int n) { return s[s.length - n]; }
    public static <T> T last(List<T> s, int n) { return s.get(s.size() - n); }
    /** The length of one dimension of a rectangular array. */
    public static int dimension(Object array, int dimension) {
        if (dimension == 0) return java.lang.reflect.Array.getLength(array);
        if (java.lang.reflect.Array.getLength(array) == 0) return trap("GetLength(" + dimension + ") of an array without rows");
        return dimension(java.lang.reflect.Array.get(array, 0), dimension - 1);
    }

    public static <T> T first(Deque<T> d, String kind, boolean remove) {
        if (d.isEmpty()) throw new CsInvalidOperationException(kind + " empty.");
        return remove ? d.removeFirst() : d.peekFirst();
    }

    public static final class CsTuple2<T1, T2> implements Comparable<CsTuple2<T1, T2>> {
        public T1 Item1; public T2 Item2;
        public CsTuple2(T1 v1, T2 v2) { Item1 = v1; Item2 = v2; }
        public CsTuple2<T1, T2> copy() { return new CsTuple2<>(Item1, Item2); }
        @Override public boolean equals(Object o) { return o instanceof CsTuple2<?, ?> t && Objects.equals(Item1, t.Item1) && Objects.equals(Item2, t.Item2); }
        @Override public int hashCode() { return Objects.hash(Item1, Item2); }
        @Override public String toString() { return "(" + str(Item1) + ", " + str(Item2) + ")"; }
        @Override public int compareTo(CsTuple2<T1, T2> t) {
            Comparator<Object> order = defaultOrder();
            int c = 0;
            if (c == 0) c = order.compare(Item1, t.Item1);
            if (c == 0) c = order.compare(Item2, t.Item2);
            return c;
        }
    }
    public static final class CsTuple3<T1, T2, T3> implements Comparable<CsTuple3<T1, T2, T3>> {
        public T1 Item1; public T2 Item2; public T3 Item3;
        public CsTuple3(T1 v1, T2 v2, T3 v3) { Item1 = v1; Item2 = v2; Item3 = v3; }
        public CsTuple3<T1, T2, T3> copy() { return new CsTuple3<>(Item1, Item2, Item3); }
        @Override public boolean equals(Object o) { return o instanceof CsTuple3<?, ?, ?> t && Objects.equals(Item1, t.Item1) && Objects.equals(Item2, t.Item2) && Objects.equals(Item3, t.Item3); }
        @Override public int hashCode() { return Objects.hash(Item1, Item2, Item3); }
        @Override public String toString() { return "(" + str(Item1) + ", " + str(Item2) + ", " + str(Item3) + ")"; }
        @Override public int compareTo(CsTuple3<T1, T2, T3> t) {
            Comparator<Object> order = defaultOrder();
            int c = 0;
            if (c == 0) c = order.compare(Item1, t.Item1);
            if (c == 0) c = order.compare(Item2, t.Item2);
            if (c == 0) c = order.compare(Item3, t.Item3);
            return c;
        }
    }
    public static final class CsTuple4<T1, T2, T3, T4> implements Comparable<CsTuple4<T1, T2, T3, T4>> {
        public T1 Item1; public T2 Item2; public T3 Item3; public T4 Item4;
        public CsTuple4(T1 v1, T2 v2, T3 v3, T4 v4) { Item1 = v1; Item2 = v2; Item3 = v3; Item4 = v4; }
        public CsTuple4<T1, T2, T3, T4> copy() { return new CsTuple4<>(Item1, Item2, Item3, Item4); }
        @Override public boolean equals(Object o) { return o instanceof CsTuple4<?, ?, ?, ?> t && Objects.equals(Item1, t.Item1) && Objects.equals(Item2, t.Item2) && Objects.equals(Item3, t.Item3) && Objects.equals(Item4, t.Item4); }
        @Override public int hashCode() { return Objects.hash(Item1, Item2, Item3, Item4); }
        @Override public String toString() { return "(" + str(Item1) + ", " + str(Item2) + ", " + str(Item3) + ", " + str(Item4) + ")"; }
        @Override public int compareTo(CsTuple4<T1, T2, T3, T4> t) {
            Comparator<Object> order = defaultOrder();
            int c = 0;
            if (c == 0) c = order.compare(Item1, t.Item1);
            if (c == 0) c = order.compare(Item2, t.Item2);
            if (c == 0) c = order.compare(Item3, t.Item3);
            if (c == 0) c = order.compare(Item4, t.Item4);
            return c;
        }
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
        public static long minUnsigned(long a, long b) { return Long.compareUnsigned(a, b) <= 0 ? a : b; }
        public static long maxUnsigned(long a, long b) { return Long.compareUnsigned(a, b) >= 0 ? a : b; }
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

    /** Any other custom format: sections, digits and groups, % and text, as .NET writes them. */
    private static String picture(Number n, String format) {
        boolean binary = n instanceof Double || n instanceof Float;
        BigDecimal value = binary ? new BigDecimal(n.doubleValue()).round(new MathContext(n instanceof Float ? 7 : 15, RoundingMode.HALF_EVEN)) : new BigDecimal(n.toString());
        boolean negative = value.signum() < 0 || binary && value.signum() == 0 && 1 / n.doubleValue() < 0;
        value = value.abs();
        List<String> sections = sections(format);
        int at = section(sections, value.signum() == 0 ? 2 : negative ? 1 : 0);
        while (true) {
            String f = sections.get(at);
            int whole = 0, part = 0, wholeZeros = 0, partZeros = 0, scale = 0, commas = 0;
            boolean point = false, grouped = false;
            for (int i = 0; i < f.length(); i++) {
                char c = f.charAt(i);
                if (c == '0' || c == '#') {
                    if (point) { part++; if (c == '0') partZeros = part; }
                    else { if (commas > 0 && whole > 0) grouped = true; commas = 0; whole++; if (c == '0' || wholeZeros > 0) wholeZeros++; }
                } else if (c == '.') point = true;
                else if (c == ',' && !point && whole > 0) commas++;
                else if (c == '%') scale += 2;
                else if (c == '\u2030') scale += 3;
                else if (c == '\\') i++;
                else if (c == '\'' || c == '"') i = quoted(f, i);
                else if ((c == 'E' || c == 'e') && f.substring(i + 1).matches("(?s)[+-]?0.*")) return trap("format string " + format);
            }
            BigDecimal v = value.movePointRight(scale - 3 * commas).setScale(part, RoundingMode.HALF_UP);
            if (v.signum() == 0 && value.signum() != 0) {   // rounded to nothing: the section for zero
                value = BigDecimal.ZERO;
                int zero = section(sections, 2);
                if (zero != at) { at = zero; continue; }
            }
            String digits = v.toPlainString(), after = "";
            int dot = digits.indexOf('.');
            if (dot >= 0) { after = digits.substring(dot + 1); digits = digits.substring(0, dot); }
            if (digits.equals("0")) digits = "";
            int keep = part;
            while (keep > partZeros && after.charAt(keep - 1) == '0') keep--;
            digits = "0".repeat(Math.max(0, wholeZeros - digits.length())) + digits;
            StringBuilder out = new StringBuilder();
            int left = digits.length(), slots = whole, shown = 0;
            point = false;
            for (int i = 0; i < f.length(); i++) {
                char c = f.charAt(i);
                if (c == '0' || c == '#' || c == '.') {
                    if (!point) {
                        int stay = c == '.' ? 0 : --slots;
                        while (left > stay) {
                            out.append(digits.charAt(digits.length() - left--));
                            if (grouped && left > 0 && left % 3 == 0) out.append(',');
                        }
                        if (c == '.') { point = true; if (keep > 0) out.append('.'); }
                    } else if (c != '.' && shown < keep) out.append(after.charAt(shown++));
                } else if (c == '\\') { if (++i < f.length()) out.append(f.charAt(i)); }
                else if (c == '\'' || c == '"') { int end = quoted(f, i); out.append(f, i + 1, Math.min(end, f.length())); i = end; }
                else if (c != ',') out.append(c);
            }
            // a double that rounds to nothing keeps its sign, if there is anything to put it before
            if (NET >= 11 && v.signum() == 0 && section(sections, 1) == 1) return out.toString();   // not in .NET 11, if there is a section for negative numbers
            return negative && at == 0 && (v.signum() != 0 || binary && out.length() > 0) ? "-" + out : out.toString();
        }
    }
    private static int quoted(String f, int from) { int end = f.indexOf(f.charAt(from), from + 1); return end < 0 ? f.length() : end; }
    private static int section(List<String> all, int wanted) { return wanted < all.size() && !all.get(wanted).isEmpty() ? wanted : 0; }
    private static List<String> sections(String f) {
        List<String> all = new ArrayList<>();
        int from = 0;
        for (int i = 0; i < f.length(); i++) {
            char c = f.charAt(i);
            if (c == '\\') i++;
            else if (c == '\'' || c == '"') i = quoted(f, i);
            else if (c == ';') { all.add(f.substring(from, i)); from = i + 1; }
        }
        all.add(f.substring(Math.min(from, f.length())));
        return all;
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
                    } else if (!spec.matches("([A-Za-z]\\d*)?|(#,##)?0(\\.0+)?")) {
                        piece = picture(n, parts[1]);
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
                    } else if (spec.matches("[bB]\\d*") && (n instanceof Integer || n instanceof Long)) {
                        String bits = n instanceof Integer ? Integer.toBinaryString(n.intValue()) : Long.toBinaryString(n.longValue());
                        int w = spec.length() > 1 ? Integer.parseInt(spec.substring(1)) : 0;
                        piece = "0".repeat(Math.max(0, w - bits.length())) + bits;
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
    public static boolean strStartsWith(String s, char c) { return !s.isEmpty() && s.charAt(0) == c; }
    public static boolean strEndsWith(String s, char c) { return !s.isEmpty() && s.charAt(s.length() - 1) == c; }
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
    public static String strSubstring(String s, int start) {
        if (start < 0) throw new CsArgumentOutOfRangeException("startIndex", "StartIndex cannot be less than zero.");
        if (start > s.length()) throw new CsArgumentOutOfRangeException("startIndex", "startIndex cannot be larger than length of string.");
        return s.substring(start);
    }
    public static String strSubstring(String s, int start, int length) {
        if (start < 0 || start > s.length()) return strSubstring(s, start);
        if (length < 0) throw new CsArgumentOutOfRangeException("length", "Length cannot be less than zero.");
        if (start > s.length() - length) throw new CsArgumentOutOfRangeException("length", "Index and length must refer to a location within the string.");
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
            for (Object member : e.getEnumConstants()) if (member instanceof CsValued known ? known.enumValue() == v : ((Enum<?>) member).ordinal() == v) return true;
            return false;
        }
        public static <E extends Enum<E>> E parse(Class<E> e, String name) { return parse(e, name, false); }
        public static <E extends Enum<E>> E parse(Class<E> e, String name, boolean ignoreCase) {
            for (E val : e.getEnumConstants()) {
                if (ignoreCase ? val.name().equalsIgnoreCase(name.trim()) : val.name().equals(name.trim())) return val;
            }
            throw new CsArgumentException("Requested value '" + name + "' was not found.");
        }
        /** Ordered by their numbers taken as unsigned, as in .NET. */
        public static <E extends Enum<E>> E[] values(Class<E> e) {
            E[] all = e.getEnumConstants().clone();
            try {
                var number = e.getMethod("enumValue");
                Arrays.sort(all, (a, b) -> { try { return Long.compareUnsigned(((Number) number.invoke(a)).longValue(), ((Number) number.invoke(b)).longValue()); } catch (ReflectiveOperationException x) { throw new IllegalStateException(x); } });
            } catch (NoSuchMethodException plain) { }   // declared in order
            return all;
        }
        public static String[] getNames(Class<?> e) {
            Object[] cs = e.getEnumConstants();
            String[] names = new String[cs.length];
            for (int i = 0; i < cs.length; i++) names[i] = ((Enum<?>) cs[i]).name();
            return names;
        }
    }

    private static final java.util.regex.Pattern WHOLE = java.util.regex.Pattern.compile("[ \\t-\\r]*([+-]?[0-9]+)[ \\t-\\r]*\u0000*");
    private static final java.util.regex.Pattern REAL = java.util.regex.Pattern.compile("[ \\t-\\r]*([+-]?(?:[0-9][0-9,]*(?:\\.[0-9]*)?|\\.[0-9]+)(?:[eE][+-]?[0-9]+)?)[ \\t-\\r]*");
    /** The number in s, or null where .NET reports a wrong format. */
    private static BigInteger whole(String s) { var m = WHOLE.matcher(s); return m.matches() ? new BigInteger(m.group(1)) : null; }
    private static Double real(String s) {
        var m = REAL.matcher(s);
        if (m.matches()) return Double.parseDouble(m.group(1).replace(",", ""));
        switch (s.trim().toLowerCase(Locale.ROOT)) {
            case "nan": case "-nan": case "+nan": return Double.NaN;
            case "infinity": case "+infinity": case "\u221e": return Double.POSITIVE_INFINITY;
            case "-infinity": case "-\u221e": return Double.NEGATIVE_INFINITY;
        }
        return null;
    }
    private static <T> T parsed(String s, T value) {
        if (value == null) throw new CsFormatException("The input string '" + s + "' was not in a correct format.");
        return value;
    }
    private static String given(String s) { if (s == null) throw new CsArgumentNullException("s"); return s; }
    public static int parseInt(String s) {
        BigInteger v = parsed(s, whole(given(s)));
        if (v.bitLength() > 31) throw new CsOverflowException("Value was either too large or too small for an Int32.");
        return v.intValue();
    }
    public static long parseLong(String s) {
        BigInteger v = parsed(s, whole(given(s)));
        if (v.bitLength() > 63) throw new CsOverflowException("Value was either too large or too small for an Int64.");
        return v.longValue();
    }
    public static long parseUnsigned(String s, int bits) {
        BigInteger v = parsed(s, whole(given(s)));
        if (v.signum() < 0 || v.bitLength() > bits) throw new CsOverflowException("Value was either too large or too small for a UInt" + bits + ".");
        return v.longValue();
    }
    private static void within(Object a, int i, int n) {
        if (a == null) throw new CsArgumentNullException("array");
        if (i < 0 || n < 0 || i > java.lang.reflect.Array.getLength(a) - n) trap("a part outside an array");
    }
    public static void arrayCopy(Object a, int i, Object b, int j, int n) { within(a, i, n); within(b, j, n); System.arraycopy(a, i, b, j, n); }
    public static void arrayClear(Object a, int i, int n) {
        within(a, i, n);
        Object zero = java.lang.reflect.Array.get(java.lang.reflect.Array.newInstance(a.getClass().getComponentType(), 1), 0);
        for (int k = i; k < i + n; k++) java.lang.reflect.Array.set(a, k, zero);
    }
    public static int strCompareAt(String a, int i, String b, int j, int n) {
        if (a == null || b == null || i < 0 || j < 0 || n < 0 || i > a.length() || j > b.length()) return CsRuntime.<Integer>trap("string.CompareOrdinal outside a string");
        return a.substring(i, Math.min(a.length(), i + n)).compareTo(b.substring(j, Math.min(b.length(), j + n)));
    }
    public static int strIndexOfAny(String s, char[] any) {
        for (int i = 0; i < s.length(); i++) for (char c : any) if (s.charAt(i) == c) return i;
        return -1;
    }
    public static void listRemoveRange(List<?> list, int at, int n) {
        if (at < 0 || n < 0 || at > list.size() - n) trap("List.RemoveRange outside the list");
        list.subList(at, at + n).clear();
    }
    public static void exit(int code) { System.out.flush(); System.err.flush(); System.exit(code); }
    public static String readAll() {
        try { return new String(System.in.readAllBytes(), java.nio.charset.StandardCharsets.UTF_8); }
        catch (java.io.IOException e) { return CsRuntime.<String>trap("reading standard input: " + e); }
    }
    public static double parseDouble(String s) { return parsed(s, real(given(s))); }
    public static boolean tryParseInt(String s, CsRef<Integer> out) {
        BigInteger v = s == null ? null : whole(s); boolean ok = v != null && v.bitLength() <= 31;
        out.value = ok ? v.intValue() : 0;
        return ok;
    }
    public static boolean tryParseLong(String s, CsRef<Long> out) {
        BigInteger v = s == null ? null : whole(s); boolean ok = v != null && v.bitLength() <= 63;
        out.value = ok ? v.longValue() : 0L;
        return ok;
    }
    public static boolean tryParseDouble(String s, CsRef<Double> out) {
        Double v = s == null ? null : real(s);
        out.value = v != null ? v : 0.0;
        return v != null;
    }
    public static boolean tryParseBool(String s, CsRef<Boolean> out) {
        if (s == null) { out.value = false; return false; }
        String t = s.trim();
        if (t.equalsIgnoreCase("true")) { out.value = true; return true; }
        if (t.equalsIgnoreCase("false")) { out.value = false; return true; }
        out.value = false; return false;
    }

    /** The result of a query. As in C#, every enumeration runs the query again, one element at a time. */
    /** A List: two of them are equal only if they are the same one, unlike Java's. */
    public static class CsList<T> extends ArrayList<T> {
        public CsList() { }
        public CsList(int capacity) { super(capacity); }
        public CsList(Collection<? extends T> items) { super(items); }
        @Override public boolean equals(Object other) { return this == other; }
        @Override public int hashCode() { return System.identityHashCode(this); }
    }
    public static class CsQuery<T> extends AbstractList<T> {
        @Override public boolean equals(Object other) { return this == other; }   // as every sequence of .NET
        @Override public int hashCode() { return System.identityHashCode(this); }
        private final Supplier<Iterator<T>> start;
        CsQuery(Supplier<Iterator<T>> start) { this.start = start; }
        @Override public Iterator<T> iterator() { return start.get(); }
        @Override public int size() { int n = 0; for (Iterator<T> i = iterator(); i.hasNext(); i.next()) n++; return n; }
        @Override public T get(int index) {
            int n = 0;
            for (T x : this) if (n++ == index) return x;
            throw new IndexOutOfBoundsException(index);
        }
        @Override public Object[] toArray() { return CsLinq.toList(this).toArray(); }
        @Override public <A> A[] toArray(A[] to) { return CsLinq.toList(this).toArray(to); }
    }
    /** A sorted query, which ThenBy can refine. */
    public static final class CsOrdered<T> extends CsQuery<T> {
        final Iterable<T> source;
        final Comparator<T> order;
        CsOrdered(Iterable<T> source, Comparator<T> order) {
            super(() -> { List<T> all = CsLinq.toList(source); all.sort(order); return all.iterator(); });
            this.source = source;
            this.order = order;
        }
    }
    /** An iterator that knows how to look for its next element. */
    private abstract static class Steps<T> implements Iterator<T> {
        T next;
        private boolean ready, done;
        /** Sets next and returns true, or returns false at the end. */
        abstract boolean step();
        @Override public boolean hasNext() {
            if (!ready && !done) { ready = step(); done = !ready; }
            return ready;
        }
        @Override public T next() {
            if (!hasNext()) throw new NoSuchElementException();
            ready = false;
            return next;
        }
    }

    /** A method with yield. ``run`` goes on at State, and says whether it stopped at an element. */
    public static final class CsSteps<T> implements Iterator<T>, CsEnumerator<T> {
        public int State;
        private Function<CsSteps<T>, Boolean> run;
        private T value;
        private boolean ready;
        public boolean Yield(T value) { this.value = value; return true; }
        public boolean End() { State = -1; return false; }
        @Override public boolean hasNext() {
            if (ready) return true;
            if (State < 0) return false;
            try { ready = run.apply(this); } catch (Throwable e) { State = -1; throw e; }   // it ends there, as in C#
            return ready;
        }
        @Override public T next() {
            if (!hasNext()) throw new NoSuchElementException();
            ready = false;
            return value;
        }
        @Override public boolean MoveNext() { ready = false; return hasNext(); }
        @Override public T get_Current() { return value; }
    }
    // ---- tasks --------------------------------------------------------------------------------------------------

    public static class CsAggregateException extends CsException {
        private final List<CsException> inner;
        private final String text;
        public CsAggregateException(List<CsException> inner) { this(null, inner); }
        public CsAggregateException(CsException... inner) { this(null, Arrays.asList(inner)); }
        public CsAggregateException(String text) { this(text, List.of()); }
        public CsAggregateException(String text, CsException... inner) { this(text, Arrays.asList(inner)); }
        public CsAggregateException(String text, List<CsException> inner) { super(null, inner.isEmpty() ? null : inner.get(0)); this.text = text; this.inner = new CsList<>(inner); }
        @Override public String getMessage() {
            StringBuilder all = new StringBuilder(text == null ? "One or more errors occurred." : text);
            for (CsException e : inner) all.append(" (").append(e.getMessage()).append(")");
            return all.toString();
        }
        public List<CsException> get_InnerExceptions() { return inner; }
        public CsAggregateException Flatten() {
            List<CsException> flat = new ArrayList<>();
            Deque<CsAggregateException> open = new ArrayDeque<>(List.of(this));
            while (!open.isEmpty()) for (CsException e : open.remove().inner) if (e instanceof CsAggregateException more) open.add(more); else flat.add(e);
            return new CsAggregateException(text, flat);
        }
    }
    public static class CsOperationCanceledException extends CsSystemException {
        public CsOperationCanceledException() { }
        public CsOperationCanceledException(String msg) { super(msg); }
        public CsOperationCanceledException(String msg, Throwable cause) { super(msg, cause); }
        public CsOperationCanceledException(CsCancellationToken token) { }
        @Override protected String standard() { return "The operation was canceled."; }
    }
    public static class CsTaskCanceledException extends CsOperationCanceledException {
        public CsTaskCanceledException() { }
        public CsTaskCanceledException(String msg) { super(msg); }
        @Override protected String standard() { return "A task was canceled."; }
    }
    public static class CsTimeoutException extends CsSystemException {
        public CsTimeoutException() { }
        public CsTimeoutException(String msg) { super(msg); }
        public CsTimeoutException(String msg, Throwable cause) { super(msg, cause); }
        @Override protected String standard() { return "The operation has timed out."; }
    }

    private static final java.util.concurrent.ExecutorService POOL = java.util.concurrent.Executors.newCachedThreadPool(CsRuntime::background);
    private static final class Timer {   // made when the first one is needed
        static final java.util.concurrent.ScheduledThreadPoolExecutor ALL = new java.util.concurrent.ScheduledThreadPoolExecutor(1, CsRuntime::background);
        static { ALL.setRemoveOnCancelPolicy(true); }
        static java.util.concurrent.Future<?> in(long millis, Runnable then) { return ALL.schedule(() -> POOL.execute(then), millis, java.util.concurrent.TimeUnit.MILLISECONDS); }
    }
    private static Thread background(Runnable r) { Thread t = new Thread(r); t.setDaemon(true); return t; }
    /** Ends the program, as an exception does that no task can hold. */
    private static void crash(Throwable e) { Thread.getDefaultUncaughtExceptionHandler().uncaughtException(Thread.currentThread(), e); System.exit(1); }
    public static void sleep(int millis) { try { Thread.sleep(millis); } catch (InterruptedException e) { throw new IllegalStateException(e); } }
    private static final Object ATOMIC = new Object();
    public static <T> T atomic(Supplier<T> update) { synchronized (ATOMIC) { return update.get(); } }

    /** The body of an async method under way. It has a thread of its own, but the one that starts or continues it
     *  waits until it ends or has to wait at an await: never do both run, and all happens in the order of .NET. */
    private static final class Part implements Runnable {
        static final ThreadLocal<Part> NOW = new ThreadLocal<>();
        private final Runnable body;
        private final java.util.concurrent.Semaphore go = new java.util.concurrent.Semaphore(0);
        private java.util.concurrent.Semaphore back;
        private volatile Thread runs, caller;
        private Part(Runnable body) { this.body = body; }

        static void start(Runnable body) { Part p = new Part(body); p.hand(() -> POOL.execute(p)); }
        void resume() { hand(go::release); }
        private void hand(Runnable on) {
            java.util.concurrent.Semaphore done = new java.util.concurrent.Semaphore(0);
            back = done;
            caller = Thread.currentThread();
            Part mine = NOW.get();
            on.run();
            try { while (!done.tryAcquire(1, java.util.concurrent.TimeUnit.SECONDS)) check(mine); } catch (InterruptedException e) { throw new IllegalStateException(e); }
        }
        /** In .NET the start of an async method runs on the thread of its caller and can take a lock that this one holds. */
        private void check(Part mine) {
            Thread t = runs;
            if (t == null || t.getState() != Thread.State.BLOCKED) return;
            var info = java.lang.management.ManagementFactory.getThreadMXBean().getThreadInfo(t.getId());
            if (info == null) return;
            for (Thread c = Thread.currentThread(); c != null; c = mine == null ? null : mine.caller, mine = null)
                if (info.getLockOwnerId() == c.getId()) trap("async method that takes a lock its caller holds");
        }
        @Override public void run() {
            NOW.set(this);
            runs = Thread.currentThread();
            try { body.run(); } catch (Throwable e) { crash(e); }
            NOW.remove();
            back.release();
        }
        /** Returns to the caller. ``when`` is given what continues this; it says false if there is nothing to wait for. */
        void park(Predicate<Runnable> when) {
            java.util.concurrent.Semaphore done = back;
            if (!when.test(this::resume)) return;
            done.release();
            go.acquireUninterruptibly();
        }
    }

    /** A Task, also for ValueTask. */
    public static class CsTask {
        private static final int RUNNING = 0, DONE = 1, FAULTED = 2, CANCELED = 3;
        private int state;
        private Object value;
        private List<CsException> errors = List.of();
        private List<Runnable> then = new ArrayList<>(0);
        private final List<Boolean> awaits = new ArrayList<>(0);
        boolean later;   // what waits for this one continues on another thread

        final boolean finish(int how, Object value, List<CsException> errors) {
            List<Runnable> waiting;
            List<Boolean> kinds;
            synchronized (this) {
                if (state != RUNNING) return false;
                state = how; this.value = value; this.errors = errors;
                waiting = then; kinds = awaits; then = null;
                notifyAll();
            }
            // as .NET does it: here go on the first await and all that only counts, and meanwhile the other awaits elsewhere
            int first = later ? -1 : kinds.indexOf(true);
            for (int i = 0; i < waiting.size(); i++) if (later || kinds.get(i) && i != first) POOL.execute(waiting.get(i));
            if (!later) for (int i = 0; i < waiting.size(); i++) if (!kinds.get(i) || i == first) waiting.get(i).run();
            return true;
        }
        final void fail(Throwable e, boolean canCancel) {
            if (e instanceof Error) crash(e);
            CsException known = caught(e);
            finish(canCancel && known instanceof CsOperationCanceledException ? CANCELED : FAULTED, null, List.of(known));
        }
        private synchronized boolean tryThen(Runnable next, boolean await) { if (state != RUNNING) return false; then.add(next); awaits.add(await); return true; }
        final void then(Runnable next) { if (!tryThen(next, false)) next.run(); }
        final void like(CsTask other) { other.then(() -> finish(other.state, other.value, other.errors)); }
        private synchronized int state() { return state; }
        private Object outcome() {
            if (state() == DONE) return value;
            throw errors.isEmpty() ? new CsTaskCanceledException() : errors.get(0);
        }
        private synchronized void block() { while (state == RUNNING) try { wait(); } catch (InterruptedException e) { throw new IllegalStateException(e); } }

        public void Join() {
            block();
            if (state() == DONE) return;
            throw new CsAggregateException(errors.isEmpty() || state() == CANCELED ? List.of(new CsTaskCanceledException()) : errors);
        }
        Object result() { Join(); return value; }
        public boolean get_IsCompleted() { return state() != RUNNING; }
        public boolean get_IsCompletedSuccessfully() { return state() == DONE; }
        public boolean get_IsFaulted() { return state() == FAULTED; }
        public boolean get_IsCanceled() { return state() == CANCELED; }
        public CsAggregateException get_Exception() { return state() == FAULTED ? new CsAggregateException(errors) : null; }
        public CsTask AsTask() { return this; }
        /** ``then`` runs on another thread when this one ends, however it ends. */
        public static CsTask Continue(CsTask task, Consumer<CsTask> then) { CsTask t = new CsTask(); task.then(() -> later(t, CsCancellationToken.NONE, () -> { then.accept(task); t.finish(DONE, null, List.of()); })); return t; }
        public static <R> CsTaskOf<R> ContinueOf(CsTask task, Function<CsTask, R> then) { CsTaskOf<R> t = new CsTaskOf<>(); task.then(() -> later(t, CsCancellationToken.NONE, () -> t.finish(DONE, then.apply(task), List.of()))); return t; }
        public static <T> CsTask Continue(CsTaskOf<T> task, Consumer<CsTaskOf<T>> then) { return Continue((CsTask) task, x -> then.accept(task)); }
        public static <T, R> CsTaskOf<R> ContinueOf(CsTaskOf<T> task, Function<CsTaskOf<T>, R> then) { return ContinueOf((CsTask) task, x -> then.apply(task)); }

        // what an async method turns into
        private static <C extends CsTask> C run(C task, Supplier<?> body) {
            try { task.finish(DONE, body.get(), List.of()); } catch (Throwable e) { task.fail(e, true); }
            return task;
        }
        public static CsTask Async(Runnable body) { CsTask t = new CsTask(); Part.start(() -> run(t, () -> { body.run(); return null; })); return t; }
        public static <T> CsTaskOf<T> AsyncOf(Supplier<T> body) { CsTaskOf<T> t = new CsTaskOf<>(); Part.start(() -> run(t, body)); return t; }
        public static CsTask Now(Runnable body) { return run(new CsTask(), () -> { body.run(); return null; }); }
        public static <T> CsTaskOf<T> NowOf(Supplier<T> body) { return run(new CsTaskOf<>(), body); }
        public static void Await(CsTask task) { Part.NOW.get().park(next -> task.tryThen(next, true)); task.outcome(); }
        @SuppressWarnings("unchecked") public static <T> T AwaitOf(CsTaskOf<T> task) { Part.NOW.get().park(next -> ((CsTask) task).tryThen(next, true)); return (T) ((CsTask) task).outcome(); }
        public static void Yielded() { Part.NOW.get().park(next -> { POOL.execute(next); return true; }); }
        public static void Blocked(CsTask task) { task.block(); task.outcome(); }
        @SuppressWarnings("unchecked") public static <T> T BlockedOf(CsTaskOf<T> task) { ((CsTask) task).block(); return (T) ((CsTask) task).outcome(); }
        public static void Main(Supplier<CsTask> body) { Blocked(body.get()); }
        public static <T> T MainOf(Supplier<CsTaskOf<T>> body) { return CsTask.<T>BlockedOf(body.get()); }

        public static CsTask get_CompletedTask() { return FromResultOf(null); }
        public static <T> CsTaskOf<T> FromResultOf(T value) { CsTaskOf<T> t = new CsTaskOf<>(); t.finish(DONE, value, List.of()); return t; }
        public static CsTask FromException(CsException e) { return FromExceptionOf(e); }
        public static <T> CsTaskOf<T> FromExceptionOf(CsException e) { CsTaskOf<T> t = new CsTaskOf<>(); t.finish(FAULTED, null, List.of(e)); return t; }
        public static CsTask FromCanceled(CsCancellationToken token) { return FromCanceledOf(token); }
        public static <T> CsTaskOf<T> FromCanceledOf(CsCancellationToken token) {
            if (!token.get_IsCancellationRequested()) throw new CsArgumentOutOfRangeException("cancellationToken");
            CsTaskOf<T> t = new CsTaskOf<>(); t.finish(CANCELED, null, List.of()); return t;
        }

        public static CsTask Delay(CsTimeSpan time) { return Delay((int) time.millis); }
        public static CsTask Delay(CsTimeSpan time, CsCancellationToken token) { return Delay((int) time.millis, token); }
        public static CsTask Delay(int millis) { return Delay(millis, CsCancellationToken.NONE); }
        public static CsTask Delay(int millis, CsCancellationToken token) {
            if (millis < -1) throw new CsArgumentOutOfRangeException("millisecondsDelay", "The value needs to be either -1 (signifying an infinite timeout), 0 or a positive integer.");
            CsTask t = new CsTask();
            if (token.get_IsCancellationRequested()) t.finish(CANCELED, null, List.of());
            else if (millis == 0) t.finish(DONE, null, List.of());
            else {
                t.later = token.get_CanBeCanceled();
                var timer = millis < 0 ? null : Timer.in(millis, () -> t.finish(DONE, null, List.of()));
                var end = token.Register(() -> { if (timer != null) timer.cancel(false); t.finish(CANCELED, null, List.of()); });
                if (token.get_CanBeCanceled()) t.then(end::Dispose);
            }
            return t;
        }

        private static <C extends CsTask> C later(C task, CsCancellationToken token, Runnable work) {
            if (token.get_IsCancellationRequested()) { task.finish(CANCELED, null, List.of()); return task; }
            POOL.execute(() -> {
                if (token.get_IsCancellationRequested()) { task.finish(CANCELED, null, List.of()); return; }
                try { work.run(); } catch (Throwable e) { task.fail(e, token.get_IsCancellationRequested()); }
            });
            return task;
        }
        public static CsTask Run(Runnable work) { return Run(work, CsCancellationToken.NONE); }
        public static CsTask Run(Runnable work, CsCancellationToken token) { CsTask t = new CsTask(); return later(t, token, () -> { work.run(); t.finish(DONE, null, List.of()); }); }
        public static <T> CsTaskOf<T> RunOf(Supplier<T> work) { return RunOf(work, CsCancellationToken.NONE); }
        public static <T> CsTaskOf<T> RunOf(Supplier<T> work, CsCancellationToken token) { CsTaskOf<T> t = new CsTaskOf<>(); return later(t, token, () -> t.finish(DONE, work.get(), List.of())); }
        public static CsTask RunTask(Supplier<? extends CsTask> work) { return RunTask(work, CsCancellationToken.NONE); }
        public static CsTask RunTask(Supplier<? extends CsTask> work, CsCancellationToken token) { CsTask t = new CsTask(); return later(t, token, () -> t.like(work.get())); }
        public static <T> CsTaskOf<T> RunTaskOf(Supplier<CsTaskOf<T>> work) { return RunTaskOf(work, CsCancellationToken.NONE); }
        public static <T> CsTaskOf<T> RunTaskOf(Supplier<CsTaskOf<T>> work, CsCancellationToken token) { CsTaskOf<T> t = new CsTaskOf<>(); return later(t, token, () -> t.like(work.get())); }

        private static <C extends CsTask> C all(C whole, Iterable<? extends CsTask> tasks, Supplier<?> value) {
            List<CsTask> parts = parts(tasks);
            List<CsTask> bad = Collections.synchronizedList(new ArrayList<>());   // in the order in which they failed
            Runnable end = () -> {
                List<CsException> errors = new ArrayList<>();
                boolean canceled = false;
                for (CsTask t : bad) { if (t.state() == FAULTED) errors.addAll(t.errors); canceled |= t.state() == CANCELED; }
                if (!errors.isEmpty()) whole.finish(FAULTED, null, errors);
                else if (canceled) whole.finish(CANCELED, null, List.of());
                else whole.finish(DONE, value.get(), List.of());
            };
            var left = new java.util.concurrent.atomic.AtomicInteger(parts.size());
            if (parts.isEmpty()) end.run();
            for (CsTask t : parts) t.then(() -> { if (t.state() != DONE) bad.add(t); if (left.decrementAndGet() == 0) end.run(); });
            return whole;
        }
        private static List<CsTask> parts(Iterable<? extends CsTask> tasks) {
            given(tasks);
            List<CsTask> parts = new ArrayList<>();
            for (CsTask t : tasks) { if (t == null) throw new CsArgumentException("The tasks argument included a null value.", "tasks"); parts.add(t); }
            return parts;
        }
        public static CsTask WhenAll(Iterable<? extends CsTask> tasks) { return all(new CsTask(), tasks, () -> null); }
        @SuppressWarnings("unchecked") public static <T, A> CsTaskOf<A> WhenAllOf(Iterable<CsTaskOf<T>> tasks, Function<List<T>, A> array) {
            List<CsTaskOf<T>> parts = CsLinq.toList(tasks);
            return all(new CsTaskOf<A>(), parts, () -> { List<T> values = new ArrayList<>(); for (CsTask t : parts) values.add((T) t.value); return array.apply(values); });
        }
        private static <C extends CsTask> CsTaskOf<C> any(Iterable<C> tasks) {
            CsTaskOf<C> first = new CsTaskOf<>();
            List<CsTask> parts = parts(tasks);
            if (parts.isEmpty()) throw new CsArgumentException("The tasks argument contains no tasks.", "tasks");
            for (CsTask t : parts) if (!t.tryThen(() -> first.finish(DONE, t, List.of()), false)) { first.finish(DONE, t, List.of()); break; }
            return first;
        }
        @SuppressWarnings("unchecked") public static CsTaskOf<CsTask> WhenAny(Iterable<? extends CsTask> tasks) { return any((Iterable<CsTask>) tasks); }
        public static <T> CsTaskOf<CsTaskOf<T>> WhenAnyOf(Iterable<CsTaskOf<T>> tasks) { return any(tasks); }
        public static void WaitAll(Iterable<? extends CsTask> tasks) {
            List<CsTask> parts = parts(tasks);
            List<CsException> errors = new ArrayList<>();
            for (CsTask t : parts) { t.block(); if (t.state() == FAULTED) errors.addAll(t.errors); else if (t.state() == CANCELED) errors.add(new CsTaskCanceledException()); }
            if (!errors.isEmpty()) throw new CsAggregateException(errors);
        }
        public static int WaitAny(Iterable<? extends CsTask> tasks) { List<CsTask> parts = parts(tasks); return parts.isEmpty() ? -1 : parts.indexOf(BlockedOf(any(parts))); }
    }
    public static final class CsTaskOf<T> extends CsTask {
        @SuppressWarnings("unchecked") public T get_Result() { return (T) result(); }
        @Override public CsTaskOf<T> AsTask() { return this; }
    }

    private static class Source {
        final CsTask task;
        Source(CsTask task, boolean later) { this.task = task; task.later = later; }
        final void once(boolean first) { if (!first) throw new CsInvalidOperationException("An attempt was made to transition a task to a final state when it had already completed."); }
        public boolean TrySetException(CsException e) { return task.finish(CsTask.FAULTED, null, List.of(e)); }
        public boolean TrySetCanceled() { return task.finish(CsTask.CANCELED, null, List.of()); }
        public void SetException(CsException e) { once(TrySetException(e)); }
        public void SetCanceled() { once(TrySetCanceled()); }
    }
    public static final class CsTaskCompletionSource extends Source {
        public CsTaskCompletionSource() { this(false); }
        public CsTaskCompletionSource(boolean later) { super(new CsTask(), later); }
        public CsTask get_Task() { return task; }
        public boolean TrySetResult() { return task.finish(CsTask.DONE, null, List.of()); }
        public void SetResult() { once(TrySetResult()); }
    }
    public static final class CsTaskCompletionSourceOf<T> extends Source {
        public CsTaskCompletionSourceOf() { this(false); }
        public CsTaskCompletionSourceOf(boolean later) { super(new CsTaskOf<T>(), later); }
        @SuppressWarnings("unchecked") public CsTaskOf<T> get_Task() { return (CsTaskOf<T>) task; }
        public boolean TrySetResult(T value) { return task.finish(CsTask.DONE, value, List.of()); }
        public void SetResult(T value) { once(TrySetResult(value)); }
    }

    public static final class CsCancellationTokenRegistration {
        private final Runnable end;
        private CsCancellationTokenRegistration(Runnable end) { this.end = end; }
        public void Dispose() { end.run(); }
    }
    public static final class CsCancellationToken {
        public static final CsCancellationToken NONE = new CsCancellationToken(null);
        private final CsCancellationTokenSource source;
        private CsCancellationToken(CsCancellationTokenSource source) { this.source = source; }
        public static CsCancellationToken get_None() { return NONE; }
        public boolean get_CanBeCanceled() { return source != null; }
        public boolean get_IsCancellationRequested() { return source != null && source.get_IsCancellationRequested(); }
        public void ThrowIfCancellationRequested() { if (get_IsCancellationRequested()) throw new CsOperationCanceledException(this); }
        public CsCancellationTokenRegistration Register(Runnable then) { return new CsCancellationTokenRegistration(source == null ? () -> { } : source.register(then)); }
    }
    public static final class CsCancellationTokenSource {
        private final Deque<Runnable> then = new ArrayDeque<>();
        private final CsCancellationToken token = new CsCancellationToken(this);
        private boolean canceled;
        private java.util.concurrent.Future<?> timer;
        public CsCancellationTokenSource() { }
        public CsCancellationTokenSource(int millis) { CancelAfter(millis); }
        public CsCancellationTokenSource(CsTimeSpan time) { CancelAfter(time); }
        public CsCancellationToken get_Token() { return token; }
        public synchronized boolean get_IsCancellationRequested() { return canceled; }
        private Runnable register(Runnable call) {
            Runnable own = () -> call.run();   // the same one may be given twice
            synchronized (this) { if (!canceled) { then.push(own); return () -> { synchronized (this) { then.remove(own); } }; } }
            call.run();
            return () -> { };
        }
        public void Cancel() {
            synchronized (this) { if (canceled) return; canceled = true; }
            List<CsException> errors = new ArrayList<>();
            while (true) {   // the last registered first
                Runnable next;
                synchronized (this) { next = then.poll(); }
                if (next == null) break;
                try { next.run(); } catch (RuntimeException e) { errors.add(caught(e)); }
            }
            if (!errors.isEmpty()) throw new CsAggregateException(errors);
        }
        public void CancelAfter(CsTimeSpan time) { CancelAfter((int) time.millis); }
        public synchronized void CancelAfter(int millis) {
            if (timer != null) timer.cancel(false);
            if (!canceled && millis >= 0) timer = Timer.in(millis, this::Cancel);
        }
        public synchronized void Dispose() { if (timer != null) timer.cancel(false); }
        public static CsCancellationTokenSource CreateLinkedTokenSource(CsCancellationToken a, CsCancellationToken b) { CsCancellationTokenSource both = CreateLinkedTokenSource(a); b.Register(both::Cancel); return both; }
        public static CsCancellationTokenSource CreateLinkedTokenSource(CsCancellationToken a) { CsCancellationTokenSource own = new CsCancellationTokenSource(); a.Register(own::Cancel); return own; }
    }

    public static final class CsSemaphoreSlim {
        private final Deque<CsTask> waiting = new ArrayDeque<>();
        private final int most;
        private int free;
        public CsSemaphoreSlim(int free) { this(free, Integer.MAX_VALUE); }
        public CsSemaphoreSlim(int free, int most) { this.free = free; this.most = most; }
        public synchronized int get_CurrentCount() { return free; }
        public CsTask WaitAsync() { return WaitAsync(CsCancellationToken.NONE); }
        public CsTask WaitAsync(CsCancellationToken token) {
            CsTask t = new CsTask();
            if (token.get_IsCancellationRequested()) { t.finish(CsTask.CANCELED, null, List.of()); return t; }
            synchronized (this) {
                if (free > 0) { free--; t.finish(CsTask.DONE, null, List.of()); return t; }
                t.later = true;
                waiting.add(t);
            }
            var end = token.Register(() -> {
                synchronized (this) { if (!waiting.remove(t)) return; }
                t.finish(CsTask.CANCELED, null, List.of(new CsOperationCanceledException()));
            });
            if (token.get_CanBeCanceled()) t.then(end::Dispose);
            return t;
        }
        public void Join() { WaitAsync().block(); }
        public int Release() { return Release(1); }
        public int Release(int count) {
            List<CsTask> next = new ArrayList<>();
            int before;
            synchronized (this) {
                before = free;
                if (most - free < count) throw new CsSemaphoreFullException();
                for (int i = 0; i < count; i++) if (waiting.isEmpty()) free++; else next.add(waiting.remove());
            }
            for (CsTask t : next) t.finish(CsTask.DONE, null, List.of());
            return before;
        }
        public void Dispose() { }
    }
    public static final class CsStopwatch {
        private long before, since;
        private boolean on;
        public static CsStopwatch StartNew() { CsStopwatch w = new CsStopwatch(); w.Start(); return w; }
        public void Start() { if (!on) { on = true; since = System.nanoTime(); } }
        public void Stop() { if (on) { before += System.nanoTime() - since; on = false; } }
        public void Reset() { on = false; before = 0; }
        public void Restart() { Reset(); Start(); }
        public boolean get_IsRunning() { return on; }
        public long get_ElapsedMilliseconds() { return (before + (on ? System.nanoTime() - since : 0)) / 1000000; }
        public CsTimeSpan get_Elapsed() { return new CsTimeSpan(get_ElapsedMilliseconds()); }
    }
    public static class CsSemaphoreFullException extends CsSystemException {
        @Override protected String standard() { return "Adding the specified count to the semaphore would cause it to exceed its maximum count."; }
    }

    /** An IEnumerator. */
    public interface CsEnumerator<T> {
        boolean MoveNext();
        T get_Current();
        default void Dispose() { }
    }
    /** Current; before the first element and after the last a number is 0, not null. */
    public static <T> T current(CsEnumerator<T> all, T none) { T now = all.get_Current(); return now == null ? none : now; }
    public static <T> CsEnumerator<T> enumerator(Iterable<T> all) {
        given(all);
        Iterator<T> in = all.iterator();
        if (in instanceof CsSteps<T> steps) return steps;
        return new CsEnumerator<>() {
            T current;
            public boolean MoveNext() { boolean more = in.hasNext(); current = more ? in.next() : null; return more; }
            public T get_Current() { return current; }
        };
    }
    /** What Java's own loops ask for. */
    @SuppressWarnings("unchecked") public static <T> Iterator<T> iterator(CsEnumerator<T> all) {
        if (all instanceof CsSteps<?> steps) return (Iterator<T>) steps;
        return new Iterator<>() {
            boolean asked, more;
            public boolean hasNext() { if (!asked) { more = all.MoveNext(); asked = true; } return more; }
            public T next() { if (!hasNext()) throw new NoSuchElementException(); asked = false; return all.get_Current(); }
        };
    }
    private static void given(Object all) { if (all == null) throw new CsNullReferenceException("Object reference not set to an instance of an object."); }
    /** A class of the program that can be enumerated. It is a List only so that it goes wherever an IEnumerable goes. */
    public interface CsEnumerable<T> extends List<T> {
        private List<T> all() { return CsLinq.toList(this::iterator); }
        @Override default int size() { return all().size(); }
        @Override default boolean isEmpty() { return !iterator().hasNext(); }
        @Override default boolean contains(Object o) { return all().contains(o); }
        @Override default Object[] toArray() { return all().toArray(); }
        @Override default <A> A[] toArray(A[] to) { return all().toArray(to); }
        @Override default boolean containsAll(Collection<?> c) { return all().containsAll(c); }
        @Override default T get(int index) { return all().get(index); }
        @Override default int indexOf(Object o) { return all().indexOf(o); }
        @Override default int lastIndexOf(Object o) { return all().lastIndexOf(o); }
        @Override default ListIterator<T> listIterator() { return Collections.unmodifiableList(all()).listIterator(); }
        @Override default ListIterator<T> listIterator(int index) { return Collections.unmodifiableList(all()).listIterator(index); }
        @Override default List<T> subList(int from, int to) { return Collections.unmodifiableList(all()).subList(from, to); }
        @Override default Spliterator<T> spliterator() { return all().spliterator(); }
        @Override default boolean add(T x) { throw new UnsupportedOperationException(); }
        @Override default boolean remove(Object o) { throw new UnsupportedOperationException(); }
        @Override default boolean addAll(Collection<? extends T> c) { throw new UnsupportedOperationException(); }
        @Override default boolean addAll(int index, Collection<? extends T> c) { throw new UnsupportedOperationException(); }
        @Override default boolean removeAll(Collection<?> c) { throw new UnsupportedOperationException(); }
        @Override default boolean retainAll(Collection<?> c) { throw new UnsupportedOperationException(); }
        @Override default void clear() { throw new UnsupportedOperationException(); }
        @Override default T set(int index, T x) { throw new UnsupportedOperationException(); }
        @Override default void add(int index, T x) { throw new UnsupportedOperationException(); }
        @Override default T remove(int index) { throw new UnsupportedOperationException(); }
    }
    /** As in C#, nothing of the method runs before the first element is asked for, and each enumeration starts anew. */
    public static <T> List<T> iterate(Supplier<Function<CsSteps<T>, Boolean>> start) { return new CsQuery<>(() -> iterateOnce(start)); }
    public static <T> CsSteps<T> iterateOnce(Supplier<Function<CsSteps<T>, Boolean>> start) {
        CsSteps<T> steps = new CsSteps<>();
        steps.run = start.get();
        return steps;
    }
    /** A foreach that a yield return interrupts. */
    public static final class CsWalk<T> {
        private final Iterator<T> in;
        private CsWalk(Iterator<T> in) { this.in = in; }
        public boolean Next() { return in.hasNext(); }
        public T Value() { return in.next(); }
    }
    public static <T> CsWalk<T> walk(Iterable<T> all) { return new CsWalk<>(all.iterator()); }

    public static final class CsLinq {
        /** An array seen as a list: what is stored in the array later shows. */
        private abstract static class ArrayView<T> extends AbstractList<T> implements RandomAccess { }
        public static <T> List<T> of(T[] src) { if (src == null) throw new CsArgumentNullException("source"); return Arrays.asList(src); }
        public static List<Integer> of(int[] src) { given(src); return new ArrayView<>() { public Integer get(int i) { return src[i]; } public int size() { return src.length; } }; }
        public static List<Long> of(long[] src) { given(src); return new ArrayView<>() { public Long get(int i) { return src[i]; } public int size() { return src.length; } }; }
        public static List<Double> of(double[] src) { given(src); return new ArrayView<>() { public Double get(int i) { return src[i]; } public int size() { return src.length; } }; }
        public static List<Character> of(char[] src) { given(src); return new ArrayView<>() { public Character get(int i) { return src[i]; } public int size() { return src.length; } }; }
        public static List<Character> of(String src) { return new CsQuery<>(() -> src.chars().mapToObj(c -> (char) c).iterator()); }
        public static List<Boolean> of(boolean[] src) { given(src); return new ArrayView<>() { public Boolean get(int i) { return src[i]; } public int size() { return src.length; } }; }
        /** A list to read at once: the source itself when it is one. */
        private static <T> List<T> all(Iterable<T> src) { return src instanceof List<T> l && !(src instanceof CsQuery) ? l : toList(src); }
        private static <T> T given(T src) { if (src == null) throw new CsArgumentNullException("source"); return src; }

        public static <T> List<T> where(Iterable<T> src, Predicate<T> test) {
            given(src);
            return new CsQuery<>(() -> new Steps<T>() {
                final Iterator<T> in = src.iterator();
                boolean step() { while (in.hasNext()) { next = in.next(); if (test.test(next)) return true; } return false; }
            });
        }
        public static <T, R> List<R> select(Iterable<T> src, Function<T, R> fn) {
            given(src);
            return new CsQuery<>(() -> { Iterator<T> in = src.iterator(); return new Iterator<R>() {
                public boolean hasNext() { return in.hasNext(); }
                public R next() { return fn.apply(in.next()); }
            }; });
        }
        public static <T, R> List<R> selectIndexed(Iterable<T> src, BiFunction<T, Integer, R> fn) {
            given(src);
            return new CsQuery<>(() -> { Iterator<T> in = src.iterator(); return new Iterator<R>() {
                int at;
                public boolean hasNext() { return in.hasNext(); }
                public R next() { return fn.apply(in.next(), at++); }
            }; });
        }
        public static <T, R> List<R> selectMany(Iterable<T> src, Function<T, Iterable<R>> fn) {
            given(src);
            return new CsQuery<>(() -> new Steps<R>() {
                final Iterator<T> in = src.iterator();
                Iterator<R> part = Collections.emptyIterator();
                boolean step() {
                    while (!part.hasNext()) { if (!in.hasNext()) return false; part = fn.apply(in.next()).iterator(); }
                    next = part.next();
                    return true;
                }
            });
        }
        public static <T, K> CsOrdered<T> orderBy(Iterable<T> src, Function<T, K> key) { return new CsOrdered<>(given(src), by(key, false)); }
        public static <T, K> CsOrdered<T> orderByDescending(Iterable<T> src, Function<T, K> key) { return new CsOrdered<>(given(src), by(key, true)); }
        public static <T, K> CsOrdered<T> thenBy(CsOrdered<T> src, Function<T, K> key) { return new CsOrdered<>(src.source, src.order.thenComparing(by(key, false))); }
        public static <T, K> CsOrdered<T> thenByDescending(CsOrdered<T> src, Function<T, K> key) { return new CsOrdered<>(src.source, src.order.thenComparing(by(key, true))); }
        private static <T, K> Comparator<T> by(Function<T, K> key, boolean down) {
            Comparator<K> order = defaultOrder();
            return down ? (a, b) -> order.compare(key.apply(b), key.apply(a)) : (a, b) -> order.compare(key.apply(a), key.apply(b));
        }
        public static <T> List<T> distinct(Iterable<T> src) {
            given(src);
            return new CsQuery<>(() -> { Set<T> seen = new HashSet<>(); return where(src, seen::add).iterator(); });
        }
        public static <T> List<T> take(Iterable<T> src, int n) {
            given(src);
            return new CsQuery<>(() -> n <= 0 ? Collections.emptyIterator() : new Steps<T>() {
                final Iterator<T> in = src.iterator();
                int left = n;
                boolean step() { if (left-- <= 0 || !in.hasNext()) return false; next = in.next(); return true; }
            });
        }
        public static <T> List<T> skip(Iterable<T> src, int n) {
            given(src);
            return new CsQuery<>(() -> { Iterator<T> in = src.iterator(); for (int i = 0; i < n && in.hasNext(); i++) in.next(); return in; });
        }
        public static <T> List<T> takeWhile(Iterable<T> src, Predicate<T> test) {
            given(src);
            return new CsQuery<>(() -> new Steps<T>() {
                final Iterator<T> in = src.iterator();
                boolean step() { if (!in.hasNext()) return false; next = in.next(); return test.test(next); }
            });
        }
        public static <T> List<T> skipWhile(Iterable<T> src, Predicate<T> test) {
            given(src);
            return new CsQuery<>(() -> { boolean[] on = {false}; return where(src, x -> on[0] || (on[0] = !test.test(x))).iterator(); });
        }
        public static <T> List<T> concat(Iterable<T> first, Iterable<T> second) {
            given(first); given(second);
            return new CsQuery<>(() -> new Steps<T>() {
                Iterator<T> in = first.iterator();
                boolean more = true;
                boolean step() {
                    if (more && !in.hasNext()) { more = false; in = second.iterator(); }
                    if (!in.hasNext()) return false;
                    next = in.next();
                    return true;
                }
            });
        }
        public static <T> List<T> ofType(Iterable<?> src, Class<T> type) {
            given(src);
            return new CsQuery<>(() -> new Steps<T>() {
                final Iterator<?> in = src.iterator();
                boolean step() { while (in.hasNext()) { Object x = in.next(); if (type.isInstance(x)) { next = type.cast(x); return true; } } return false; }
            });
        }
        public static <T> List<T> cast(Iterable<?> src, Class<T> type) { return select(src, x -> type.cast(x)); }
        public static <T> List<T> append(Iterable<T> src, T item) { return concat(src, Collections.singletonList(item)); }
        public static <T> List<T> prepend(Iterable<T> src, T item) { return concat(Collections.singletonList(item), src); }
        public static <T> List<T> reverse(Iterable<T> src) {
            given(src);
            return new CsQuery<>(() -> { List<T> all = toList(src); Collections.reverse(all); return all.iterator(); });
        }
        public static <T> List<T> union(Iterable<T> first, Iterable<T> second) { return distinct(concat(first, second)); }
        public static <T> List<T> intersect(Iterable<T> first, Iterable<T> second) {
            return new CsQuery<>(() -> { Set<T> keep = toHashSet(second); return where(first, keep::remove).iterator(); });
        }
        public static <T> List<T> except(Iterable<T> first, Iterable<T> second) {
            return new CsQuery<>(() -> { Set<T> seen = toHashSet(second); return where(first, seen::add).iterator(); });
        }
        public static <A, B, R> List<R> zip(Iterable<A> first, Iterable<B> second, BiFunction<A, B, R> fn) {
            given(first); given(second);
            return new CsQuery<>(() -> { Iterator<A> a = first.iterator(); Iterator<B> b = second.iterator(); return new Iterator<R>() {
                public boolean hasNext() { return a.hasNext() && b.hasNext(); }
                public R next() { return fn.apply(a.next(), b.next()); }
            }; });
        }
        public static <A, B> List<CsTuple2<A, B>> zip(Iterable<A> first, Iterable<B> second) { return zip(first, second, (a, b) -> new CsTuple2<>(a, b)); }
        public static <T> List<T> defaultIfEmpty(Iterable<T> src, T fallback) {
            return new CsQuery<>(() -> { Iterator<T> in = src.iterator(); return in.hasNext() ? in : Collections.singletonList(fallback).iterator(); });
        }
        public static <T, K> List<CsGrouping<K, T>> groupBy(Iterable<T> src, Function<T, K> keyFn) { return groupBy(src, keyFn, x -> x); }
        public static <T, K, V> List<CsGrouping<K, V>> groupBy(Iterable<T> src, Function<T, K> keyFn, Function<T, V> valFn) {
            given(src);
            return new CsQuery<>(() -> {
                Map<K, CsGrouping<K, V>> groups = new LinkedHashMap<>();
                for (T x : src) groups.computeIfAbsent(keyFn.apply(x), k -> new CsGrouping<K, V>(k, List.of())).add(valFn.apply(x));
                return groups.values().iterator();
            });
        }
        public static <T, C, R> List<R> selectMany(Iterable<T> src, Function<T, Iterable<C>> fn, BiFunction<T, C, R> result) {
            return selectMany(src, x -> select(fn.apply(x), y -> result.apply(x, y)));
        }
        /** Pairs in the order of the outer sequence. As in .NET, a null key has no partner. */
        public static <T, U, K, R> List<R> join(Iterable<T> outer, Iterable<U> inner, Function<T, K> outerKey, Function<U, K> innerKey, BiFunction<T, U, R> result) {
            given(outer); given(inner);
            return new CsQuery<>(() -> {
                Iterator<T> in = outer.iterator();
                if (!in.hasNext()) return Collections.emptyIterator();   // the inner one is not read then
                Map<K, List<U>> groups = byKey(inner, innerKey);
                return selectMany(new CsQuery<>(() -> in), (T x) -> { List<U> with = groups.getOrDefault(outerKey.apply(x), List.of()); return select(with, y -> result.apply(x, y)); }).iterator();
            });
        }
        public static <T, U, K, R> List<R> groupJoin(Iterable<T> outer, Iterable<U> inner, Function<T, K> outerKey, Function<U, K> innerKey, BiFunction<T, List<U>, R> result) {
            given(outer); given(inner);
            return new CsQuery<>(() -> {
                Iterator<T> in = outer.iterator();
                if (!in.hasNext()) return Collections.emptyIterator();
                Map<K, List<U>> groups = byKey(inner, innerKey);
                return select(new CsQuery<>(() -> in), (T x) -> result.apply(x, groups.getOrDefault(outerKey.apply(x), List.of()))).iterator();
            });
        }
        private static <U, K> Map<K, List<U>> byKey(Iterable<U> src, Function<U, K> key) {
            Map<K, List<U>> groups = new HashMap<>();
            for (U x : src) { K k = key.apply(x); if (k != null) groups.computeIfAbsent(k, n -> new ArrayList<>()).add(x); }
            return groups;
        }
        public static <T, K> CsLookup<K, T> toLookup(Iterable<T> src, Function<T, K> keyFn) { return toLookup(src, keyFn, x -> x); }
        public static <T, K, V> CsLookup<K, V> toLookup(Iterable<T> src, Function<T, K> keyFn, Function<T, V> valFn) {
            CsLookup<K, V> out = new CsLookup<>();
            for (CsGrouping<K, V> g : groupBy(src, keyFn, valFn)) out.add(g);
            return out;
        }
        public static List<Integer> range(int start, int count) {
            if (count < 0) throw new CsArgumentOutOfRangeException("count");
            return new CsQuery<>(() -> IntStream.range(0, count).mapToObj(i -> start + i).iterator());
        }
        public static <T> List<T> repeat(T element, int count) {
            if (count < 0) throw new CsArgumentOutOfRangeException("count");
            return Collections.nCopies(count, element);
        }

        // What follows runs the query.
        public static <T> List<T> toList(Iterable<T> src) { List<T> out = new CsList<>(); for (T x : given(src)) out.add(x); return out; }
        public static <T> Set<T> toHashSet(Iterable<T> src) { Set<T> out = new CsSet<>(); for (T x : given(src)) out.add(x); return out; }
        public static <T> T[] toArray(Iterable<T> src, IntFunction<T[]> make) { return toList(src).toArray(make.apply(0)); }
        public static int[] toIntArray(Iterable<Integer> src) { return toList(src).stream().mapToInt(x -> x).toArray(); }
        public static long[] toLongArray(Iterable<Long> src) { return toList(src).stream().mapToLong(x -> x).toArray(); }
        public static double[] toDoubleArray(Iterable<Double> src) { return toList(src).stream().mapToDouble(x -> x).toArray(); }
        public static boolean[] toBooleanArray(Iterable<Boolean> src) { List<Boolean> all = toList(src); boolean[] out = new boolean[all.size()]; for (int i = 0; i < out.length; i++) out[i] = all.get(i); return out; }
        public static float[] toFloatArray(Iterable<Float> src) { List<Float> all = toList(src); float[] out = new float[all.size()]; for (int i = 0; i < out.length; i++) out[i] = all.get(i); return out; }
        public static char[] toCharArray(Iterable<Character> src) { StringBuilder s = new StringBuilder(); for (char c : src) s.append(c); return s.toString().toCharArray(); }
        public static <T, K, V> Map<K, V> toDictionary(Iterable<T> src, Function<T, K> keyFn, Function<T, V> valFn) {
            Map<K, V> out = new CsDictionary<>();
            for (T x : given(src)) dictAdd(out, keyFn.apply(x), valFn.apply(x));
            return out;
        }
        public static <T> int count(Iterable<T> src) { int n = 0; for (T x : given(src)) n++; return n; }
        public static <T> int count(Iterable<T> src, Predicate<T> test) { return count(where(src, test)); }
        public static <T> boolean any(Iterable<T> src) { return given(src).iterator().hasNext(); }
        public static <T> boolean any(Iterable<T> src, Predicate<T> test) { return where(src, test).iterator().hasNext(); }
        public static <T> boolean all(Iterable<T> src, Predicate<T> test) { for (T x : given(src)) if (!test.test(x)) return false; return true; }
        public static <T> boolean contains(Iterable<T> src, T item) { for (T x : given(src)) if (Objects.equals(x, item)) return true; return false; }
        public static <T> boolean sequenceEqual(Iterable<T> first, Iterable<T> second) { return new ArrayList<>(toList(first)).equals(toList(second)); }
        private static CsException none() { return new CsInvalidOperationException("Sequence contains no elements" + (NET >= 11 ? "." : "")); }
        public static <T> T first(Iterable<T> src) { Iterator<T> i = given(src).iterator(); if (!i.hasNext()) throw none(); return i.next(); }
        public static <T> T firstOrDefault(Iterable<T> src, T other) { Iterator<T> i = given(src).iterator(); return i.hasNext() ? i.next() : other; }
        public static <T> T last(Iterable<T> src) { List<T> l = all(given(src)); if (l.isEmpty()) throw none(); return l.get(l.size() - 1); }
        public static <T> T lastOrDefault(Iterable<T> src, T other) { List<T> l = all(given(src)); return l.isEmpty() ? other : l.get(l.size() - 1); }
        public static <T> T single(Iterable<T> src) { if (!given(src).iterator().hasNext()) throw none(); return singleOrDefault(src, null); }
        public static <T> T singleOrDefault(Iterable<T> src, T other) {
            Iterator<T> i = given(src).iterator();
            if (!i.hasNext()) return other;
            T only = i.next();
            if (i.hasNext()) throw new CsInvalidOperationException("Sequence contains more than one element");
            return only;
        }
        public static <T> T elementAt(Iterable<T> src, int index) {
            int n = 0;
            if (index >= 0) for (T x : given(src)) if (n++ == index) return x;
            throw new CsArgumentOutOfRangeException("index", "Index was out of range. Must be non-negative and less than the size of the collection.");
        }
        public static <T> T aggregate(Iterable<T> src, BinaryOperator<T> fn) {
            Iterator<T> i = given(src).iterator();
            if (!i.hasNext()) throw none();
            T sum = i.next();
            while (i.hasNext()) sum = fn.apply(sum, i.next());
            return sum;
        }
        public static <T, A> A aggregate(Iterable<T> src, A seed, BiFunction<A, T, A> fn) { A sum = seed; for (T x : given(src)) sum = fn.apply(sum, x); return sum; }
        public static int sum(Iterable<Integer> src) { int n = 0; for (int x : given(src)) n = Math.addExact(n, x); return n; }
        public static long sumLong(Iterable<Long> src) { long n = 0; for (long x : given(src)) n = Math.addExact(n, x); return n; }
        public static double sumDouble(Iterable<Double> src) { double n = 0; for (double x : given(src)) n += x; return n; }
        public static BigDecimal sumDecimal(Iterable<BigDecimal> src) { BigDecimal n = BigDecimal.ZERO; for (BigDecimal x : given(src)) n = CsDecimal.add(n, x); return n; }
        public static double average(Iterable<? extends Number> src) {
            double sum = 0; long whole = 0, n = 0; boolean fraction = false;
            for (Number x : src) { n++; if (x instanceof Double d) { fraction = true; sum += d; } else whole = Math.addExact(whole, x.longValue()); }
            if (n == 0) throw none();
            return (fraction ? sum : (double) whole) / n;
        }
        // The first of equals wins. A NaN is the smallest number, as in the default order.
        private static <T> T best(Iterable<T> src, Comparator<T> order) {
            Iterator<T> i = given(src).iterator();
            if (!i.hasNext()) throw none();
            T best = i.next();
            while (i.hasNext()) { T x = i.next(); if (order.compare(x, best) < 0) best = x; }
            return best;
        }
        public static <T> T min(Iterable<T> src) { return best(src, defaultOrder()); }
        public static <T> T max(Iterable<T> src) { Comparator<T> order = defaultOrder(); return best(src, (a, b) -> order.compare(b, a)); }
        public static <T, K> T minBy(Iterable<T> src, Function<T, K> key) { return best(src, by(key, false)); }
        public static <T, K> T maxBy(Iterable<T> src, Function<T, K> key) { return best(src, by(key, true)); }
    }

    /** Array.Resize: a new array of this length, or the same one when it has it already. */
    @SuppressWarnings("unchecked")
    public static <A> A resized(A array, int length) {
        if (length < 0) throw new CsArgumentOutOfRangeException("newSize", "Non-negative number required.");
        if (array == null) return CsRuntime.<A>trap("Array.Resize of null");
        int old = java.lang.reflect.Array.getLength(array);
        if (old == length) return array;
        Object made = java.lang.reflect.Array.newInstance(array.getClass().getComponentType(), length);
        System.arraycopy(array, 0, made, 0, Math.min(old, length));
        return (A) made;
    }
    /** An element of an array of T. Where C# would have the default of T, which is unknown here, there is null. */
    public static <T> T item(T[] array, int index) {
        T x = array[index];
        return x != null ? x : trap("read of an element of a generic array that is null or was never stored");
    }
    /** An array of T of which every element was stored. */
    public static <T> T[] whole(T[] array) {
        for (int i = 0; i < array.length; i++) item(array, i);
        return array;
    }
    private static final Map<Class<?>, Object> ZEROS = new java.util.concurrent.ConcurrentHashMap<>();
    /** The member of an enum with the value 0. */
    public static <E> E zero(Class<E> type) {
        return type.cast(ZEROS.computeIfAbsent(type, t -> {
            try { return t.getMethod("of", long.class).invoke(null, 0L); }
            catch (ReflectiveOperationException e) { throw new IllegalStateException(e); }
        }));
    }

    public static StringBuilder sbLength(StringBuilder s, int length) {
        if (length < 0) throw new CsArgumentOutOfRangeException("value", "Length cannot be less than zero.");
        s.setLength(length);
        return s;
    }
    public static void sbSet(StringBuilder s, int index, char c) {
        if (index < 0 || index >= s.length()) throw new CsArgumentOutOfRangeException("index", "Index was out of range. Must be non-negative and less than the size of the collection.");
        s.setCharAt(index, c);
    }
    public static StringBuilder sbInsert(StringBuilder s, int index, Object text) {
        if (index < 0 || index > s.length()) throw new CsArgumentOutOfRangeException("index", "Index was out of range. Must be non-negative and less than the size of the collection.");
        return s.insert(index, text);
    }
    public static StringBuilder sbRemove(StringBuilder s, int start, int length) {
        if (length < 0) throw new CsArgumentOutOfRangeException("length", "Length cannot be less than zero.");
        if (start < 0) throw new CsArgumentOutOfRangeException("startIndex", "StartIndex cannot be less than zero.");
        if (length > s.length() - start) throw new CsArgumentOutOfRangeException("length", "Index was out of range. Must be non-negative and less than the size of the collection.");
        return s.delete(start, start + length);
    }
    public static StringBuilder sbReplace(StringBuilder s, String from, String to) {
        String made = strReplace(s.toString(), from, to);
        s.setLength(0);
        return s.append(made);
    }

    public static <T> int listRemoveAll(List<T> list, Predicate<T> test) { int before = list.size(); list.removeIf(test); return before - list.size(); }
    public static <T> int listFindIndex(List<T> list, Predicate<T> test) { for (int i = 0; i < list.size(); i++) if (test.test(list.get(i))) return i; return -1; }
    public static <T> List<T> listGetRange(List<T> list, int index, int count) {
        if (index < 0 || count < 0) throw new CsArgumentOutOfRangeException(index < 0 ? "index" : "count", "Non-negative number required.");
        if (index > list.size() - count) throw new CsArgumentException("Offset and length were out of bounds for the array or count is greater than the number of elements from index to the end of the source collection.");
        return new CsList<>(list.subList(index, index + count));
    }
    /** Array.Reverse, for an array of any kind. */
    public static void arrayReverse(Object array) {
        for (int i = 0, j = java.lang.reflect.Array.getLength(array) - 1; i < j; i++, j--) {
            Object x = java.lang.reflect.Array.get(array, i);
            java.lang.reflect.Array.set(array, i, java.lang.reflect.Array.get(array, j));
            java.lang.reflect.Array.set(array, j, x);
        }
    }

    /** The groups of ToLookup. A key that is not there has an empty group. */
    public static final class CsLookup<K, T> extends CsList<CsGrouping<K, T>> {
        public List<T> at(K key) { for (CsGrouping<K, T> g : this) if (Objects.equals(g.get_Key(), key)) return g; return Collections.emptyList(); }
        public boolean contains(Object key) { for (CsGrouping<K, T> g : this) if (Objects.equals(g.get_Key(), key)) return true; return false; }
    }
    public interface CsFunc4<A, B, C, R> { R invoke(A a, B b, C c); }
    public interface CsFunc5<A, B, C, D, R> { R invoke(A a, B b, C c, D d); }
    public interface CsAction3<A, B, C> { void invoke(A a, B b, C c); }
    public interface CsAction4<A, B, C, D> { void invoke(A a, B b, C c, D d); }
    public static final class CsGrouping<K, T> extends CsList<T> {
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

    /**
     * The places of the elements of a Dictionary or a HashSet. .NET puts a new element where the last removed one was,
     * and lists the elements by place. Adding while the elements are listed is an error; removing is not.
     */
    private static final class Slots<E> {
        private Object[] items = new Object[8];
        private int[] freed = new int[4];
        private int used, holes, version;
        int add(E item) {
            version++;
            int at = holes > 0 ? freed[--holes] : used++;
            if (at == items.length) items = Arrays.copyOf(items, at * 2);
            items[at] = item;
            return at;
        }
        void remove(int at) {
            items[at] = null;
            if (holes == freed.length) freed = Arrays.copyOf(freed, holes * 2);
            freed[holes++] = at;
        }
        void clear() { Arrays.fill(items, 0, used, null); used = holes = 0; }
        <R> Iterator<R> iterator(Function<E, R> read, Consumer<R> drop) {
            return new Iterator<>() {
                final int seen = version;
                int at;
                R last;
                public boolean hasNext() {
                    if (version != seen) throw new CsInvalidOperationException("Collection was modified; enumeration operation may not execute.");
                    while (at < used && items[at] == null) at++;
                    return at < used;
                }
                @SuppressWarnings("unchecked") public R next() {
                    if (!hasNext()) throw new NoSuchElementException();
                    return last = read.apply((E) items[at++]);
                }
                public void remove() { drop.accept(last); }
            };
        }
    }
    private static <K> K key(K key) { if (key == null) throw new CsArgumentNullException("key"); return key; }

    /** Dictionary. */
    public static final class CsDictionary<K, V> extends AbstractMap<K, V> {
        @Override public boolean equals(Object other) { return this == other; }
        @Override public int hashCode() { return System.identityHashCode(this); }
        private static final class Entry<K, V> { final K key; V value; int at; Entry(K key, V value) { this.key = key; this.value = value; } }
        private final HashMap<K, Entry<K, V>> found = new HashMap<>();
        private final Slots<Entry<K, V>> slots = new Slots<>();
        public CsDictionary() { }
        public CsDictionary(int capacity) { if (capacity < 0) throw new CsArgumentOutOfRangeException("capacity"); }
        public CsDictionary(Map<? extends K, ? extends V> from) { if (from == null) throw new CsArgumentNullException("dictionary"); for (Map.Entry<? extends K, ? extends V> e : from.entrySet()) put(e.getKey(), e.getValue()); }
        @Override public V get(Object key) { Entry<K, V> e = found.get(key(key)); return e == null ? null : e.value; }
        @Override public boolean containsKey(Object key) { return found.containsKey(key(key)); }
        @Override public int size() { return found.size(); }
        @Override public V put(K key, V value) {
            Entry<K, V> e = found.get(key(key));
            if (e != null) { V old = e.value; e.value = value; return old; }
            e = new Entry<>(key, value);
            found.put(key, e);
            e.at = slots.add(e);
            return null;
        }
        @Override public V remove(Object key) {
            Entry<K, V> e = found.remove(key(key));
            if (e == null) return null;
            slots.remove(e.at);
            return e.value;
        }
        @Override public void clear() { found.clear(); slots.clear(); }
        @Override public Set<Map.Entry<K, V>> entrySet() {
            return new AbstractSet<>() {
                public int size() { return found.size(); }
                public Iterator<Map.Entry<K, V>> iterator() { return slots.iterator(e -> new AbstractMap.SimpleImmutableEntry<>(e.key, e.value), e -> CsDictionary.this.remove(e.getKey())); }
            };
        }
    }
    /** HashSet. */
    public static final class CsSet<T> extends AbstractSet<T> {
        @Override public boolean equals(Object other) { return this == other; }
        @Override public int hashCode() { return System.identityHashCode(this); }
        private static final class Place<T> { final T item; int at; Place(T item) { this.item = item; } }
        private final HashMap<T, Place<T>> found = new HashMap<>();
        private final Slots<Place<T>> slots = new Slots<>();
        public CsSet() { }
        public CsSet(int capacity) { if (capacity < 0) throw new CsArgumentOutOfRangeException("capacity"); }
        public CsSet(Iterable<? extends T> from) { if (from == null) throw new CsArgumentNullException("collection"); for (T x : from) add(x); }
        @Override public int size() { return found.size(); }
        @Override public boolean contains(Object item) { return found.containsKey(item); }
        @Override public boolean add(T item) {
            if (found.containsKey(item)) return false;
            Place<T> p = new Place<>(item);
            found.put(item, p);
            p.at = slots.add(p);
            return true;
        }
        @Override public boolean remove(Object item) {
            Place<T> p = found.remove(item);
            if (p == null) return false;
            slots.remove(p.at);
            return true;
        }
        @Override public void clear() { found.clear(); slots.clear(); }
        @Override public Iterator<T> iterator() { return slots.iterator(p -> p.item, this::remove); }
    }

    public static <K, V> boolean dictRemove(Map<K, V> map, K key) {
        if (!map.containsKey(key(key))) return false;
        map.remove(key);
        return true;
    }
    public static <K, V> boolean dictRemove(Map<K, V> map, K key, CsRef<V> out) { return dictTryGetValue(map, key(key), out) && dictRemove(map, key); }
    public static <K, V> boolean dictTryAdd(Map<K, V> map, K key, V value) {
        if (map.containsKey(key(key))) return false;
        map.put(key, value);
        return true;
    }
    public static <K, V> boolean dictTryGetValue(Map<K, V> map, K key, CsRef<V> out) {
        if (map.containsKey(key)) {
            out.value = map.get(key);
            return true;
        }
        out.value = null;
        return false;
    }

    public static <K, V> V dictOr(Map<K, V> map, K key, V other) { return map.containsKey(key) ? map.get(key) : other; }
    public static <K, V> V dictGet(Map<K, V> map, K key) {
        if (!map.containsKey(key)) throw new CsKeyNotFoundException("The given key '" + str(key) + "' was not present in the dictionary.");
        return map.get(key);
    }

    public static <K, V> V step(Map<K, V> map, K key, UnaryOperator<V> next) { V now = next.apply(dictGet(map, key)); map.put(key, now); return now; }
    public static <K, V> V stepAfter(Map<K, V> map, K key, UnaryOperator<V> next) { V was = dictGet(map, key); map.put(key, next.apply(was)); return was; }
    public static <T> T step(List<T> list, int at, UnaryOperator<T> next) { T now = next.apply(list.get(at)); list.set(at, now); return now; }
    public static <T> T stepAfter(List<T> list, int at, UnaryOperator<T> next) { T was = list.get(at); list.set(at, next.apply(was)); return was; }
    /** ``xs[at] = value`` where the value is used. */
    public static <K, V> V put(Map<K, V> into, K at, V value) { into.put(at, value); return value; }
    public static <T> T set(List<T> into, int at, T value) { into.set(at, value); return value; }
    public static <K, V> void dictAdd(Map<K, V> map, K key, V val) {
        if (map.containsKey(key)) throw new CsArgumentException("An item with the same key has already been added. Key: " + (map instanceof TreeMap ? "[" + str(key) + ", " + str(val) + "]" : str(key)));
        map.put(key, val);
    }

    public static <T> T listRemoveAt(List<T> list, int idx) {
        return list.remove(idx);
    }

    public static <T> void listAddRange(List<T> list, Iterable<T> items) {
        for (T x : items) list.add(x);
    }

    public static <T> boolean setEquals(Set<T> set, Iterable<T> other) { Set<T> all = CsLinq.toHashSet(other); return set.size() == all.size() && set.containsAll(all); }
    public static <T> boolean setIsSubsetOf(Set<T> set, Iterable<T> other) { return CsLinq.toHashSet(other).containsAll(set); }
    public static <T> boolean setIsSupersetOf(Set<T> set, Iterable<T> other) { return set.containsAll(CsLinq.toHashSet(other)); }
    public static <T> boolean setOverlaps(Set<T> set, Iterable<T> other) { return CsLinq.any(other, set::contains); }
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
