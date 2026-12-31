package org.junit;
/** The JUnit 4 assertions that tests commonly use, written for this repository so that the same source runs on both platforms. */
public class Assert {
    private static String text(String m) { return m == null ? "" : m + " "; }
    private static void differ(String m, Object e, Object a) { throw new AssertionError(text(m) + "expected:<" + e + "> but was:<" + a + ">"); }
    public static void fail() { throw new AssertionError(); }
    public static void fail(String m) { throw m == null ? new AssertionError() : new AssertionError(m); }
    public static void assertTrue(String m, boolean c) { if (!c) fail(m); }
    public static void assertTrue(boolean c) { assertTrue(null, c); }
    public static void assertFalse(String m, boolean c) { if (c) fail(m); }
    public static void assertFalse(boolean c) { assertFalse(null, c); }
    public static void assertNull(String m, Object a) { if (a != null) differ(m, null, a); }
    public static void assertNull(Object a) { assertNull(null, a); }
    public static void assertNotNull(String m, Object a) { if (a == null) fail(m); }
    public static void assertNotNull(Object a) { assertNotNull(null, a); }
    public static void assertSame(String m, Object e, Object a) { if (e != a) differ(m, e, a); }
    public static void assertSame(Object e, Object a) { assertSame(null, e, a); }
    public static void assertNotSame(String m, Object e, Object a) { if (e == a) fail(text(m) + "expected not same"); }
    public static void assertNotSame(Object e, Object a) { assertNotSame(null, e, a); }
    public static void assertEquals(String m, Object e, Object a) { if (e == null ? a != null : !e.equals(a)) differ(m, e, a); }
    public static void assertEquals(Object e, Object a) { assertEquals(null, e, a); }
    public static void assertNotEquals(String m, Object e, Object a) { if (e == null ? a == null : e.equals(a)) fail(text(m) + "Values should be different. Actual: " + a); }
    public static void assertNotEquals(Object e, Object a) { assertNotEquals(null, e, a); }
    public static void assertEquals(String m, long e, long a) { if (e != a) differ(m, e, a); }
    public static void assertEquals(long e, long a) { assertEquals(null, e, a); }
    public static void assertNotEquals(String m, long e, long a) { if (e == a) fail(text(m) + "Values should be different. Actual: " + a); }
    public static void assertNotEquals(long e, long a) { assertNotEquals(null, e, a); }
    public static void assertEquals(String m, double e, double a) { fail("Use assertEquals(expected, actual, delta) to compare floating-point numbers"); }
    public static void assertEquals(double e, double a) { assertEquals(null, e, a); }
    public static void assertEquals(String m, double e, double a, double d) { if (!(Double.compare(e, a) == 0 || Math.abs(e - a) <= d)) differ(m, e, a); }
    public static void assertEquals(double e, double a, double d) { assertEquals(null, e, a, d); }
    public static void assertNotEquals(String m, double e, double a, double d) { if (Double.compare(e, a) == 0 || Math.abs(e - a) <= d) fail(text(m) + "Values should be different. Actual: " + a); }
    public static void assertNotEquals(double e, double a, double d) { assertNotEquals(null, e, a, d); }
    public static void assertEquals(String m, float e, float a, float d) { if (!(Float.compare(e, a) == 0 || Math.abs(e - a) <= d)) differ(m, e, a); }
    public static void assertEquals(float e, float a, float d) { assertEquals(null, e, a, d); }
    public static void assertNotEquals(String m, float e, float a, float d) { if (Float.compare(e, a) == 0 || Math.abs(e - a) <= d) fail(text(m) + "Values should be different. Actual: " + a); }
    public static void assertNotEquals(float e, float a, float d) { assertNotEquals(null, e, a, d); }
    public static void assertEquals(String m, Object[] e, Object[] a) { assertArrayEquals(m, e, a); }
    public static void assertEquals(Object[] e, Object[] a) { assertEquals(null, e, a); }
    public static void assertArrayEquals(String m, Object[] e, Object[] a) { if (!java.util.Arrays.deepEquals(e, a)) differ(m, java.util.Arrays.deepToString(e), java.util.Arrays.deepToString(a)); }
    public static void assertArrayEquals(Object[] e, Object[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, boolean[] e, boolean[] a) { if (!java.util.Arrays.equals(e, a)) differ(m, java.util.Arrays.toString(e), java.util.Arrays.toString(a)); }
    public static void assertArrayEquals(boolean[] e, boolean[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, byte[] e, byte[] a) { if (!java.util.Arrays.equals(e, a)) differ(m, java.util.Arrays.toString(e), java.util.Arrays.toString(a)); }
    public static void assertArrayEquals(byte[] e, byte[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, char[] e, char[] a) { if (!java.util.Arrays.equals(e, a)) differ(m, java.util.Arrays.toString(e), java.util.Arrays.toString(a)); }
    public static void assertArrayEquals(char[] e, char[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, short[] e, short[] a) { if (!java.util.Arrays.equals(e, a)) differ(m, java.util.Arrays.toString(e), java.util.Arrays.toString(a)); }
    public static void assertArrayEquals(short[] e, short[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, int[] e, int[] a) { if (!java.util.Arrays.equals(e, a)) differ(m, java.util.Arrays.toString(e), java.util.Arrays.toString(a)); }
    public static void assertArrayEquals(int[] e, int[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, long[] e, long[] a) { if (!java.util.Arrays.equals(e, a)) differ(m, java.util.Arrays.toString(e), java.util.Arrays.toString(a)); }
    public static void assertArrayEquals(long[] e, long[] a) { assertArrayEquals(null, e, a); }
    public static void assertArrayEquals(String m, double[] e, double[] a, double d) { if (e == a) return; if (e == null || a == null || e.length != a.length) fail(text(m) + "array lengths differed"); for (int i = 0; i < e.length; i++) assertEquals(m, e[i], a[i], d); }
    public static void assertArrayEquals(double[] e, double[] a, double d) { assertArrayEquals(null, e, a, d); }
    public static void assertArrayEquals(String m, float[] e, float[] a, float d) { if (e == a) return; if (e == null || a == null || e.length != a.length) fail(text(m) + "array lengths differed"); for (int i = 0; i < e.length; i++) assertEquals(m, e[i], a[i], d); }
    public static void assertArrayEquals(float[] e, float[] a, float d) { assertArrayEquals(null, e, a, d); }
    public static <T> void assertThat(T a, org.hamcrest.Matcher<? super T> x) { org.hamcrest.MatcherAssert.assertThat("", a, x); }
    public static <T> void assertThat(String m, T a, org.hamcrest.Matcher<? super T> x) { org.hamcrest.MatcherAssert.assertThat(m, a, x); }
    public static <T extends Throwable> T assertThrows(Class<T> e, org.junit.function.ThrowingRunnable r) { return assertThrows(null, e, r); }
    @SuppressWarnings("unchecked") public static <T extends Throwable> T assertThrows(String m, Class<T> e, org.junit.function.ThrowingRunnable r) {
        try { r.run(); } catch (Throwable t) { if (e.isInstance(t)) return (T) t; throw new AssertionError(text(m) + "unexpected exception type thrown; expected:<" + e.getName() + "> but was:<" + t.getClass().getName() + ">"); }
        throw new AssertionError(text(m) + "expected " + e.getName() + " to be thrown, but nothing was thrown");
    }
}
