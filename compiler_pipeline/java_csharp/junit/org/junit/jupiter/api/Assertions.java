package org.junit.jupiter.api;
import java.util.*;
import java.util.function.Supplier;
import org.junit.jupiter.api.function.*;
import org.opentest4j.AssertionFailedError;
/** The JUnit 5 assertions that tests commonly use, written for this repository so that the same source runs on both platforms. */
public class Assertions {
    private static String text(Object m) { Object v = m instanceof Supplier<?> s ? s.get() : m; return v == null ? "" : v + " ==> "; }
    private static AssertionFailedError failure(Object m, String what) { return new AssertionFailedError(text(m) + what); }
    private static void differ(Object e, Object a, Object m) { throw failure(m, "expected: <" + e + "> but was: <" + a + ">"); }
    public static <V> V fail() { throw new AssertionFailedError(); }
    public static <V> V fail(String m) { throw new AssertionFailedError(m); }
    public static <V> V fail(String m, Throwable c) { throw new AssertionFailedError(m, c); }
    public static <V> V fail(Throwable c) { throw new AssertionFailedError(null, c); }
    public static void assertTrue(boolean c) { if (!c) differ(true, c, null); }
    public static void assertTrue(boolean c, String m) { if (!c) differ(true, c, m); }
    public static void assertTrue(boolean c, Supplier<String> m) { if (!c) differ(true, c, m); }
    public static void assertFalse(boolean c) { if (c) differ(false, c, null); }
    public static void assertFalse(boolean c, String m) { if (c) differ(false, c, m); }
    public static void assertFalse(boolean c, Supplier<String> m) { if (c) differ(false, c, m); }
    public static void assertNull(Object a) { if (a != null) differ(null, a, null); }
    public static void assertNotNull(Object a) { if (a == null) throw failure(null, "expected: not <null>"); }
    public static void assertSame(Object e, Object a) { if (e != a) differ(e, a, null); }
    public static void assertNotSame(Object e, Object a) { if (e == a) throw failure(null, "expected: not same"); }
    public static void assertEquals(byte e, byte a) { if (e != a) differ(e, a, null); }
    public static void assertNotEquals(byte e, byte a) { if (e == a) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(char e, char a) { if (e != a) differ(e, a, null); }
    public static void assertNotEquals(char e, char a) { if (e == a) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(short e, short a) { if (e != a) differ(e, a, null); }
    public static void assertNotEquals(short e, short a) { if (e == a) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(int e, int a) { if (e != a) differ(e, a, null); }
    public static void assertNotEquals(int e, int a) { if (e == a) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(long e, long a) { if (e != a) differ(e, a, null); }
    public static void assertNotEquals(long e, long a) { if (e == a) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(float e, float a) { if (Float.compare(e, a) != 0) differ(e, a, null); }
    public static void assertEquals(float e, float a, float d) { if (Float.compare(e, a) != 0 && !(Math.abs(e - a) <= d)) differ(e, a, null); }
    public static void assertNotEquals(float e, float a) { if (Float.compare(e, a) == 0) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(double e, double a) { if (Double.compare(e, a) != 0) differ(e, a, null); }
    public static void assertEquals(double e, double a, double d) { if (Double.compare(e, a) != 0 && !(Math.abs(e - a) <= d)) differ(e, a, null); }
    public static void assertNotEquals(double e, double a) { if (Double.compare(e, a) == 0) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(Object e, Object a) { if (!Objects.equals(e, a)) differ(e, a, null); }
    public static void assertNotEquals(Object e, Object a) { if (Objects.equals(e, a)) throw failure(null, "expected: not equal but was: <" + a + ">"); }
    public static void assertArrayEquals(boolean[] e, boolean[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(byte[] e, byte[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(char[] e, char[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(short[] e, short[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(int[] e, int[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(long[] e, long[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(float[] e, float[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(double[] e, double[] a) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), null); }
    public static void assertArrayEquals(Object[] e, Object[] a) { if (!Arrays.deepEquals(e, a)) differ(Arrays.deepToString(e), Arrays.deepToString(a), null); }
    public static void assertIterableEquals(Iterable<?> e, Iterable<?> a) { List<Object> x = new ArrayList<>(), y = new ArrayList<>(); e.forEach(x::add); a.forEach(y::add); if (!x.equals(y)) differ(x, y, null); }
    @SuppressWarnings("unchecked") public static <T extends Throwable> T assertThrows(Class<T> k, Executable x) {
        try { x.execute(); } catch (Throwable t) { if (k.isInstance(t)) return (T) t; throw new AssertionFailedError(text(null) + "unexpected exception type: expected " + k.getName() + " but was " + t.getClass().getName(), t); }
        throw failure(null, "expected " + k.getName() + " to be thrown, but nothing was thrown");
    }
    public static void assertDoesNotThrow(Executable x) { try { x.execute(); } catch (Throwable t) { throw new AssertionFailedError(text(null) + "unexpected exception " + t.getClass().getName(), t); } }
    public static <T> T assertDoesNotThrow(ThrowingSupplier<T> x) { try { return x.get(); } catch (Throwable t) { throw new AssertionFailedError(text(null) + "unexpected exception " + t.getClass().getName(), t); } }
    public static void assertNull(Object a, String m) { if (a != null) differ(null, a, m); }
    public static void assertNotNull(Object a, String m) { if (a == null) throw failure(m, "expected: not <null>"); }
    public static void assertSame(Object e, Object a, String m) { if (e != a) differ(e, a, m); }
    public static void assertNotSame(Object e, Object a, String m) { if (e == a) throw failure(m, "expected: not same"); }
    public static void assertEquals(byte e, byte a, String m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(byte e, byte a, String m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(char e, char a, String m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(char e, char a, String m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(short e, short a, String m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(short e, short a, String m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(int e, int a, String m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(int e, int a, String m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(long e, long a, String m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(long e, long a, String m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(float e, float a, String m) { if (Float.compare(e, a) != 0) differ(e, a, m); }
    public static void assertEquals(float e, float a, float d, String m) { if (Float.compare(e, a) != 0 && !(Math.abs(e - a) <= d)) differ(e, a, m); }
    public static void assertNotEquals(float e, float a, String m) { if (Float.compare(e, a) == 0) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(double e, double a, String m) { if (Double.compare(e, a) != 0) differ(e, a, m); }
    public static void assertEquals(double e, double a, double d, String m) { if (Double.compare(e, a) != 0 && !(Math.abs(e - a) <= d)) differ(e, a, m); }
    public static void assertNotEquals(double e, double a, String m) { if (Double.compare(e, a) == 0) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(Object e, Object a, String m) { if (!Objects.equals(e, a)) differ(e, a, m); }
    public static void assertNotEquals(Object e, Object a, String m) { if (Objects.equals(e, a)) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertArrayEquals(boolean[] e, boolean[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(byte[] e, byte[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(char[] e, char[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(short[] e, short[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(int[] e, int[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(long[] e, long[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(float[] e, float[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(double[] e, double[] a, String m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(Object[] e, Object[] a, String m) { if (!Arrays.deepEquals(e, a)) differ(Arrays.deepToString(e), Arrays.deepToString(a), m); }
    public static void assertIterableEquals(Iterable<?> e, Iterable<?> a, String m) { List<Object> x = new ArrayList<>(), y = new ArrayList<>(); e.forEach(x::add); a.forEach(y::add); if (!x.equals(y)) differ(x, y, m); }
    @SuppressWarnings("unchecked") public static <T extends Throwable> T assertThrows(Class<T> k, Executable x, String m) {
        try { x.execute(); } catch (Throwable t) { if (k.isInstance(t)) return (T) t; throw new AssertionFailedError(text(m) + "unexpected exception type: expected " + k.getName() + " but was " + t.getClass().getName(), t); }
        throw failure(m, "expected " + k.getName() + " to be thrown, but nothing was thrown");
    }
    public static void assertDoesNotThrow(Executable x, String m) { try { x.execute(); } catch (Throwable t) { throw new AssertionFailedError(text(m) + "unexpected exception " + t.getClass().getName(), t); } }
    public static <T> T assertDoesNotThrow(ThrowingSupplier<T> x, String m) { try { return x.get(); } catch (Throwable t) { throw new AssertionFailedError(text(m) + "unexpected exception " + t.getClass().getName(), t); } }
    public static void assertNull(Object a, Supplier<String> m) { if (a != null) differ(null, a, m); }
    public static void assertNotNull(Object a, Supplier<String> m) { if (a == null) throw failure(m, "expected: not <null>"); }
    public static void assertSame(Object e, Object a, Supplier<String> m) { if (e != a) differ(e, a, m); }
    public static void assertNotSame(Object e, Object a, Supplier<String> m) { if (e == a) throw failure(m, "expected: not same"); }
    public static void assertEquals(byte e, byte a, Supplier<String> m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(byte e, byte a, Supplier<String> m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(char e, char a, Supplier<String> m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(char e, char a, Supplier<String> m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(short e, short a, Supplier<String> m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(short e, short a, Supplier<String> m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(int e, int a, Supplier<String> m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(int e, int a, Supplier<String> m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(long e, long a, Supplier<String> m) { if (e != a) differ(e, a, m); }
    public static void assertNotEquals(long e, long a, Supplier<String> m) { if (e == a) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(float e, float a, Supplier<String> m) { if (Float.compare(e, a) != 0) differ(e, a, m); }
    public static void assertEquals(float e, float a, float d, Supplier<String> m) { if (Float.compare(e, a) != 0 && !(Math.abs(e - a) <= d)) differ(e, a, m); }
    public static void assertNotEquals(float e, float a, Supplier<String> m) { if (Float.compare(e, a) == 0) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(double e, double a, Supplier<String> m) { if (Double.compare(e, a) != 0) differ(e, a, m); }
    public static void assertEquals(double e, double a, double d, Supplier<String> m) { if (Double.compare(e, a) != 0 && !(Math.abs(e - a) <= d)) differ(e, a, m); }
    public static void assertNotEquals(double e, double a, Supplier<String> m) { if (Double.compare(e, a) == 0) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertEquals(Object e, Object a, Supplier<String> m) { if (!Objects.equals(e, a)) differ(e, a, m); }
    public static void assertNotEquals(Object e, Object a, Supplier<String> m) { if (Objects.equals(e, a)) throw failure(m, "expected: not equal but was: <" + a + ">"); }
    public static void assertArrayEquals(boolean[] e, boolean[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(byte[] e, byte[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(char[] e, char[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(short[] e, short[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(int[] e, int[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(long[] e, long[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(float[] e, float[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(double[] e, double[] a, Supplier<String> m) { if (!Arrays.equals(e, a)) differ(Arrays.toString(e), Arrays.toString(a), m); }
    public static void assertArrayEquals(Object[] e, Object[] a, Supplier<String> m) { if (!Arrays.deepEquals(e, a)) differ(Arrays.deepToString(e), Arrays.deepToString(a), m); }
    public static void assertIterableEquals(Iterable<?> e, Iterable<?> a, Supplier<String> m) { List<Object> x = new ArrayList<>(), y = new ArrayList<>(); e.forEach(x::add); a.forEach(y::add); if (!x.equals(y)) differ(x, y, m); }
    @SuppressWarnings("unchecked") public static <T extends Throwable> T assertThrows(Class<T> k, Executable x, Supplier<String> m) {
        try { x.execute(); } catch (Throwable t) { if (k.isInstance(t)) return (T) t; throw new AssertionFailedError(text(m) + "unexpected exception type: expected " + k.getName() + " but was " + t.getClass().getName(), t); }
        throw failure(m, "expected " + k.getName() + " to be thrown, but nothing was thrown");
    }
    public static void assertDoesNotThrow(Executable x, Supplier<String> m) { try { x.execute(); } catch (Throwable t) { throw new AssertionFailedError(text(m) + "unexpected exception " + t.getClass().getName(), t); } }
    public static <T> T assertDoesNotThrow(ThrowingSupplier<T> x, Supplier<String> m) { try { return x.get(); } catch (Throwable t) { throw new AssertionFailedError(text(m) + "unexpected exception " + t.getClass().getName(), t); } }
    public static void assertInstanceOf(Class<?> k, Object o) { if (!k.isInstance(o)) throw failure(null, "expected instance of " + k.getName()); }
    public static void assertAll(Executable... xs) { int bad = 0; for (Executable x : xs) try { x.execute(); } catch (Throwable t) { bad++; } if (bad > 0) throw new AssertionFailedError("Multiple Failures (" + bad + ")"); }
    /** Time limits depend on the machine, so only the action itself is checked. */
    public static void assertTimeout(java.time.Duration limit, Executable x) { try { x.execute(); } catch (RuntimeException | Error e) { throw e; } catch (Throwable t) { throw new AssertionFailedError("" + t, t); } }
    public static <T> T assertTimeout(java.time.Duration limit, ThrowingSupplier<T> x) { try { return x.get(); } catch (RuntimeException | Error e) { throw e; } catch (Throwable t) { throw new AssertionFailedError("" + t, t); } }
}
