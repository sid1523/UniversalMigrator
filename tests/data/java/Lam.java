import java.util.*;
import java.util.function.*;

public class Lam {
    @FunctionalInterface interface Tri<A, B, C, R> { R go(A a, B b, C c); }
    interface Parser { int parse(String s) throws Exception; }
    static int calls = 0;
    static int hit(int x) { calls++; return x; }
    static <T, R> List<R> map(List<T> in, Function<? super T, ? extends R> f) { List<R> out = new ArrayList<>(); for (T t : in) out.add(f.apply(t)); return out; }
    static int fold(int[] xs, int z, IntBinaryOperator op) { int a = z; for (int x : xs) a = op.applyAsInt(a, x); return a; }
    static String kind(Object o) {
        if (o instanceof Integer i && i > 10) return "bigint" + i;
        if (o instanceof Integer) return "int";
        if (o instanceof Long l) return "long" + (l + 1);
        if (o instanceof Character c) return "char" + c;
        if (o instanceof String s && !s.isEmpty()) return "str" + s.charAt(0);
        if (o instanceof int[] a) return "arr" + a.length;
        if (o instanceof List<?> x) return "list" + x.size();
        return o == null ? "null" : o.getClass().getSimpleName();
    }
    static int day(String d) {
        int extra = 0;
        int r = switch (d) {
            case "sat", "sun" -> { extra = 5; int q = d.length(); yield q * 2; }
            case "fri" -> 1;
            default -> { if (d.isEmpty()) throw new IllegalArgumentException("empty"); yield d.charAt(0); }
        };
        return r + extra;
    }
    static String old(int n) {
        String s = "";
        switch (n) { case 1: s += "one"; case 2: s += "two"; break; case 3: { s += 'c'; s += 1.5f; break; } default: s += null; }
        return s;
    }
    static long fact(int n) { return n <= 1 ? 1 : n * fact(n - 1); }
    static int depth(int n) { return n == 0 ? 0 : 1 + depth(n - 1); }
    static int inf(int n) { return inf(n + 1) + 1; }
    static int sum(int... xs) { int s = 0; for (int x : xs) s += x; return s; }
    static String va(String f, Object... xs) { return f + xs.length + Arrays.toString(xs); }
    public static void main(String[] args) throws Exception {
        System.out.println(map(List.of(1, 2, 3), x -> { int y = x * x; return y + "!"; }));
        Tri<Integer, Long, Character, String> t = (a, b, c) -> a + b + "" + c;
        System.out.println(t.go(1, 2L, 'z'));
        System.out.println(fold(new int[]{1, 2, 3, 4}, 1, (a, b) -> a * b) + " " + fold(new int[]{5, 6}, 0, Integer::sum) + " " + fold(new int[]{5, 9, 6}, 0, Math::max));
        List<Supplier<Integer>> sup = new ArrayList<>();
        for (int i = 0; i < 3; i++) { int j = i * i; sup.add(() -> { int k = j + 1; return k; }); sup.add(() -> j); }
        for (Supplier<Integer> s : sup) System.out.print(s.get() + " ");
        System.out.println();
        Function<Integer, Integer> inc = x -> x + 1, dbl = x -> x * 2;
        System.out.println(inc.andThen(dbl).apply(5) + " " + inc.compose(dbl).apply(5) + " " + Function.<Integer>identity().apply(7));
        Predicate<String> e = String::isEmpty; System.out.println(e.negate().or(s -> s == null).test("") + " " + e.test(""));
        BiFunction<Double, Double, Double> pw = Math::pow; System.out.println(pw.apply(2.0, 10.0));
        Function<String, Integer> p = Integer::parseInt; Supplier<List<String>> mk = ArrayList::new; List<String> l = mk.get(); l.add("q"); System.out.println(p.apply("12") + 1 + " " + l);
        Function<Integer, int[]> arr = int[]::new; System.out.println(arr.apply(3).length);
        for (Object o : new Object[]{5, 50, 5L, 'c', "str", "", new int[2], List.of(1), null, 2.5, new Lam()}) System.out.print(kind(o) + " ");
        System.out.println();
        System.out.println(day("sun") + " " + day("fri") + " " + day("mon") + " " + old(1) + " " + old(2) + " " + old(3) + " " + old(4));
        int i = 0; int[] a = new int[5];
        a[i++] = i; a[i++] += i++; a[i] = i = 4; a[hit(3)] += hit(2) * 3; a[4] ^= a[3]++ + ++a[0];
        System.out.println(Arrays.toString(a) + i + " " + calls);
        byte b = (byte) 200; b += 100; b >>>= 1; short sh = (short) 70000; char ch = 'a'; ch += 1; ch++; int q = 'a' + 1; float f = 1.1f * 3; double d = 1 / 3; long big = Integer.MAX_VALUE + 1; long big2 = Integer.MAX_VALUE + 1L;
        System.out.println(b + " " + sh + " " + ch + " " + q + " " + f + " " + d + " " + big + " " + big2 + " " + (char) (ch + 1) + (int) ch + " " + (ch > 98 ? 'x' : 0) + " " + (true ? 1 : 2.0));
        int k = 7; k *= 2.6; k -= 0.5; k /= 2; k <<= 33; k %= 5; System.out.println(k + " " + (5 & 3 | 8 ^ 2) + " " + (-17 % 5) + " " + (-17 / 5) + " " + (-17 >> 2) + " " + (-17 >>> 28) + " " + 5.5 % 2 + " " + 1.0 / 0 + " " + 0.0 / 0);
        System.out.println(fact(20) + " " + fact(21) + " " + depth(5000));
        try { inf(0); } catch (StackOverflowError so) { System.out.println("SOE"); }
        System.out.println(sum() + " " + sum(1) + " " + sum(1, 2, 3) + " " + sum(new int[]{4, 5}) + " " + va("f", 1, 'c', 2L, 1.5f, "s", null) + va("g"));
        outer: for (int x = 0; x < 5; x++) { for (int y = 0; y < 5; y++) { if (y == 3) continue outer; if (x == 2) break outer; System.out.print(x * y + ","); } } System.out.println();
        Parser ps = s -> { if (s.length() > 3) throw new Exception("long " + s); return s.length(); };
        try { System.out.print(ps.parse("abc") + " "); ps.parse("abcd"); } catch (Exception ex) { System.out.println(ex.getMessage() + " " + ex); }
        Object o = "s"; try { Integer z = (Integer) o; } catch (ClassCastException ex) { System.out.println(ex.getMessage()); }
        String nul = null; try { nul.length(); } catch (NullPointerException ex) { System.out.println("NPE"); }
        Runnable r = () -> System.out.println("run " + calls); r.run();
        int x = 5; x = x++ + ++x; System.out.println(x + " " + (x = 3) * x + " " + -x + " " + ~x + " " + +x);
        Integer i1 = 127, i2 = 127; Long lg = 5L; System.out.println((i1 == i2) + " " + lg.equals(5) + " " + lg.equals(5L) + " " + Integer.valueOf(5).equals(5) + " " + (lg == 5));
        do { x--; if (x == 1) continue; } while (x > 0); System.out.println(x);
    }
}
