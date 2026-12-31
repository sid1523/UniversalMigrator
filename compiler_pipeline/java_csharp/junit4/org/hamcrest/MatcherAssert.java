package org.hamcrest;
public class MatcherAssert {
    public static <T> void assertThat(T a, Matcher<? super T> x) { assertThat("", a, x); }
    public static <T> void assertThat(String m, T a, Matcher<? super T> x) { if (!x.matches(a)) throw new AssertionError(m + " Expected: " + x + " but: was " + a); }
    public static void assertThat(String m, boolean c) { if (!c) throw new AssertionError(m); }
}
