package org.hamcrest;
import java.util.*;
import java.util.function.Predicate;
/** The Hamcrest matchers that tests commonly use, written for this repository so that the same source runs on both platforms. */
public class Matchers {
    private static class Of<T> implements Matcher<T> {
        final Predicate<Object> test;
        final String text;
        Of(String text, Predicate<Object> test) { this.text = text; this.test = test; }
        public boolean matches(Object o) { return test.test(o); }
        public String toString() { return text; }
    }
    private static List<Object> list(Object o) { List<Object> all = new ArrayList<>(); for (Object x : (Iterable<?>) o) all.add(x); return all; }
    @SuppressWarnings("unchecked") private static <T extends Comparable<T>> Matcher<T> order(String text, T x, Predicate<Integer> test) { return new Of<>(text + x, o -> o != null && test.test(((T) o).compareTo(x))); }
    public static <T> Matcher<T> equalTo(T x) { return new Of<>("<" + x + ">", o -> Objects.deepEquals(o, x)); }
    public static <T> Matcher<T> is(T x) { return equalTo(x); }
    public static <T> Matcher<T> is(Matcher<T> x) { return x; }
    public static <T> Matcher<T> not(T x) { return not(equalTo(x)); }
    public static <T> Matcher<T> not(Matcher<T> x) { return new Of<>("not " + x, o -> !x.matches(o)); }
    public static Matcher<Object> anything() { return new Of<>("ANYTHING", o -> true); }
    public static Matcher<Object> nullValue() { return new Of<>("null", o -> o == null); }
    public static Matcher<Object> notNullValue() { return new Of<>("not null", o -> o != null); }
    public static <T> Matcher<T> sameInstance(T x) { return new Of<>("same as " + x, o -> o == x); }
    public static <T> Matcher<T> instanceOf(Class<?> x) { return new Of<>("an instance of " + x.getName(), o -> x.isInstance(o)); }
    public static <T> Matcher<T> hasToString(String x) { return new Of<>("with toString " + x, o -> o != null && x.equals(o.toString())); }
    public static Matcher<String> containsString(String x) { return new Of<>("containing " + x, o -> o != null && ((String) o).contains(x)); }
    public static Matcher<String> startsWith(String x) { return new Of<>("starting with " + x, o -> o != null && ((String) o).startsWith(x)); }
    public static Matcher<String> endsWith(String x) { return new Of<>("ending with " + x, o -> o != null && ((String) o).endsWith(x)); }
    public static <T extends Comparable<T>> Matcher<T> greaterThan(T x) { return order("> ", x, c -> c > 0); }
    public static <T extends Comparable<T>> Matcher<T> greaterThanOrEqualTo(T x) { return order(">= ", x, c -> c >= 0); }
    public static <T extends Comparable<T>> Matcher<T> lessThan(T x) { return order("< ", x, c -> c < 0); }
    public static <T extends Comparable<T>> Matcher<T> lessThanOrEqualTo(T x) { return order("<= ", x, c -> c <= 0); }
    public static Matcher<Double> closeTo(double x, double d) { return new Of<>("within " + d + " of " + x, o -> o != null && Math.abs((Double) o - x) - d <= 0.0); }
    public static <E> Matcher<Collection<? extends E>> hasSize(int n) { return new Of<>("size " + n, o -> o != null && ((Collection<?>) o).size() == n); }
    public static <E> Matcher<Collection<? extends E>> empty() { return new Of<>("empty", o -> o != null && ((Collection<?>) o).isEmpty()); }
    public static <T> Matcher<Iterable<? super T>> hasItem(T x) { return new Of<>("having " + x, o -> o != null && list(o).contains(x)); }
    @SafeVarargs public static <T> Matcher<Iterable<T>> hasItems(T... x) { return new Of<>("having " + Arrays.asList(x), o -> o != null && list(o).containsAll(Arrays.asList(x))); }
    @SafeVarargs public static <E> Matcher<Iterable<? extends E>> contains(E... x) { return new Of<>("" + Arrays.asList(x), o -> o != null && list(o).equals(Arrays.asList(x))); }
    @SafeVarargs public static <T> Matcher<Iterable<? extends T>> containsInAnyOrder(T... x) {
        return new Of<>("in any order " + Arrays.asList(x), o -> { if (o == null) return false; List<Object> left = list(o); for (T e : x) if (!left.remove((Object) e)) return false; return left.isEmpty(); });
    }
    @SafeVarargs public static <T> Matcher<T> allOf(Matcher<? super T>... x) { return new Of<>("all of " + Arrays.asList(x), o -> { for (Matcher<? super T> m : x) if (!m.matches(o)) return false; return true; }); }
    @SafeVarargs public static <T> Matcher<T> anyOf(Matcher<? super T>... x) { return new Of<>("any of " + Arrays.asList(x), o -> { for (Matcher<? super T> m : x) if (m.matches(o)) return true; return false; }); }
}
