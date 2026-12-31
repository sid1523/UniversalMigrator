import java.io.*;
import java.math.BigInteger;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.*;
import java.util.regex.*;
import java.util.stream.*;

public class More {
    static final int K = 3; static final String NAME = "m" + K; static int[] table; static { table = new int[K]; for (int i = 0; i < K; i++) table[i] = i * i; System.out.println("static More"); }
    interface Visitor<R> { R num(int n); R add(Expr a, Expr b); }
    interface Expr { <R> R accept(Visitor<R> v); }
    static Expr num(int n) { return new Expr() { public <R> R accept(Visitor<R> v) { return v.num(n); } }; }
    static Expr add(Expr a, Expr b) { return new Expr() { public <R> R accept(Visitor<R> v) { return v.add(a, b); } }; }
    static class Node<T> implements Iterable<T> { T val; Node<T> next; Node(T v, Node<T> n) { val = v; next = n; }
        public Iterator<T> iterator() { return new Iterator<T>() { Node<T> cur = Node.this; public boolean hasNext() { return cur != null; } public T next() { T v = cur.val; cur = cur.next; return v; } }; } }
    static class Lru<K2, V> extends LinkedHashMap<K2, V> { final int cap; Lru(int c) { super(16, 0.75f, true); cap = c; } @Override protected boolean removeEldestEntry(Map.Entry<K2, V> e) { return size() > cap; } }
    static class P implements Comparable<P> { final String n; final int a; P(String n, int a) { this.n = n; this.a = a; } String getN() { return n; } int getA() { return a; }
        @Override public int compareTo(P o) { return Integer.compare(a, o.a); } @Override public boolean equals(Object o) { if (this == o) return true; if (!(o instanceof P)) return false; P p = (P) o; return a == p.a && n.equals(p.n); } @Override public int hashCode() { return Objects.hash(n, a); } @Override public String toString() { return n + ":" + a; } }
    class Counter { int c; class Step { void go() { c++; total++; } } } int total;
    static long fib(int n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }
    static class Lazy { static { System.out.println("Lazy init"); } static int v = 9; static final int C = 4; }
    static class A { static String who() { return "A"; } String me() { return "A.me"; } String call() { return me() + who(); } } static class B extends A { static String who() { return "B"; } String me() { return "B.me/" + super.me(); } }
    static String vary(Object... xs) { return xs == null ? "null" : xs.length + ""; }
    static char grade(int s) { return s > 90 ? 'A' : s > 80 ? 'B' : 'C'; }
    static <T extends Comparable<? super T>> void bubble(T[] a) { for (int i = 0; i < a.length; i++) for (int j = 0; j + 1 < a.length - i; j++) if (a[j].compareTo(a[j + 1]) > 0) { T t = a[j]; a[j] = a[j + 1]; a[j + 1] = t; } }
    static int depth(int n) { return depth(n + 1) + 1; }
    public static void main(String[] args) throws Exception {
        System.out.println(NAME + Arrays.toString(table)); Expr e = add(num(3), add(num(4), num(5)));
        System.out.println(e.accept(new Visitor<Integer>() { public Integer num(int n) { return n; } public Integer add(Expr a, Expr b) { return a.accept(this) + b.accept(this); } }) + " " + e.<String>accept(new Visitor<>() { public String num(int n) { return "" + n; } public String add(Expr a, Expr b) { return "(" + a.accept(this) + "+" + b.accept(this) + ")"; } }));
        for (String s : new Node<>("a", new Node<>("b", null))) System.out.print(s + ";"); System.out.println();
        Lru<String, Integer> lru = new Lru<>(2); lru.put("a", 1); lru.put("b", 2); lru.get("a"); lru.put("c", 3); System.out.println(lru + " " + lru.containsKey("b"));
        List<P> ps = new ArrayList<>(Arrays.asList(new P("bob", 30), new P("al", 25), new P("cy", 30))); Collections.sort(ps); System.out.println(ps); ps.sort(Comparator.comparing(P::getA).reversed().thenComparing(P::getN, Comparator.reverseOrder())); System.out.println(ps + " " + ps.contains(new P("al", 25)) + " " + new HashSet<>(ps).size() + " " + ps.get(0).hashCode());
        System.out.println(ps.stream().collect(Collectors.groupingBy(P::getA, Collectors.mapping(P::getN, Collectors.toList()))) + " " + ps.stream().collect(Collectors.toMap(P::getN, P::getA)) + " " + ps.stream().mapToInt(P::getA).summaryStatistics().getMax() + " " + ps.stream().collect(Collectors.partitioningBy(p -> p.a > 26)));
        More m = new More(); Counter c = m.new Counter(); Counter.Step st = c.new Step(); st.go(); st.go(); System.out.println(c.c + " " + m.total + " " + fib(20)); System.out.println(Lazy.C); System.out.println(Lazy.v); System.out.println(new B().call() + " " + B.who() + vary() + vary(1, 2) + vary((Object[]) null) + vary(new int[]{1}) + " " + grade(95) + grade(85));
        Integer[] arr = {5, 2, 9, 1}; bubble(arr); System.out.println(Arrays.toString(arr)); try { depth(0); } catch (StackOverflowError x) { System.out.println("SO"); }
        System.out.println(new BigInteger("123456789012345678901234567890").multiply(BigInteger.TWO).mod(BigInteger.valueOf(97)) + " " + BigInteger.ONE.shiftLeft(100) + " " + new BigInteger("ff", 16));
        Matcher mt = Pattern.compile("(\\w+)@(\\w+)\\.com").matcher("x@y.com, bob@site.com"); while (mt.find()) System.out.print(mt.group(1) + "/" + mt.group(2) + "@" + mt.start() + " "); System.out.println("a1b22".matches("[a-z0-9]+") + " " + Arrays.toString("a1b22c".split("\\d+")));
        AtomicInteger ai = new AtomicInteger(); IntStream.range(0, 5).forEach(i -> ai.addAndGet(i)); System.out.println(ai + " " + ai.getAndIncrement() + ai.get()); ConcurrentHashMap<String, Integer> ch = new ConcurrentHashMap<>(); ch.computeIfAbsent("k", k -> k.length()); ch.merge("k", 5, (a, b) -> a * b + 1); System.out.println(ch);
        BufferedReader br = new BufferedReader(new StringReader("l1\nl2")); String line; while ((line = br.readLine()) != null) System.out.print(line + "|"); System.out.println(); StringWriter sw = new StringWriter(); new PrintWriter(sw).printf("%s-%03d", "z", 7); System.out.println(sw);
        short s = 10; s += 5; s++; s = (short) (s * 3000); byte bb = 127; bb++; char ch2 = 'z'; ch2++; int ii = 'a' * 2; float f = 16777217; double dd = 1 / 3f; long big = Integer.MAX_VALUE + 1L; int sh = 1 << 31 >> 31; System.out.println(s + " " + bb + " " + (int) ch2 + " " + ii + " " + f + " " + dd + " " + big + " " + sh + " " + (5 & 3 | 4 ^ 1) + " " + (char) ('a' + 1) + " " + (0.1f + 0.2f) + " " + (0.1f + 0.2) + " " + 1e-7 + " " + 123456789.0 + " " + 1.0e7 + " " + 0.001 + " " + Float.MAX_VALUE + " " + Double.MIN_VALUE + " " + (float) 1e40);
        Map<Character, Integer> freq = new TreeMap<>(); for (char q : "hello".toCharArray()) freq.put(q, freq.getOrDefault(q, 0) + 1); System.out.println(freq); Set<Object> mix = new LinkedHashSet<>(Arrays.asList(1, 1L, 1.0, 'a', "a", 1)); System.out.println(mix.size() + " " + mix);
        int[] cnt = {0}; Runnable r = () -> cnt[0]++; r.run(); r.run(); Function<Integer, Function<Integer, Integer>> cur = a -> b -> a * b; System.out.println(cnt[0] + " " + cur.apply(6).apply(7)); boolean t = false; t |= true; t &= !t; t ^= true; System.out.println(t); StringBuilder sb = new StringBuilder("abc"); sb.setLength(2); sb.append(1).append('c').append(2.5f).append(true).append((Object) null).deleteCharAt(0); System.out.println(sb);
        Object[] os = {1, "s", 2.5, null, new int[0], 'c', 3L}; for (Object o : os) { String d = o instanceof Integer i ? "int" + (i + 1) : o instanceof String str ? "str" + str.length() : o == null ? "nul" : o instanceof int[] ia ? "arr" + ia.length : o instanceof Number n ? "num" + n.intValue() : "?"; System.out.print(d + " "); } System.out.println();
        try { try { throw new RuntimeException("in"); } finally { System.out.println("f1"); } } catch (RuntimeException x) { Exception w = new Exception("wrap", x); System.out.println(w.getCause().getMessage() + " " + w + " " + new RuntimeException(x).getMessage()); } try { Object[] oa = new String[1]; new ArrayList<>(List.of(1, 2)).forEach(v -> { if (v == 2) throw new IllegalArgumentException("v" + v); }); } catch (IllegalArgumentException x) { System.out.println(x.getMessage()); } try { List<Integer> cm = new ArrayList<>(List.of(1, 2, 3)); for (Integer v : cm) cm.remove(v); } catch (ConcurrentModificationException x) { System.out.println("CME"); } try { Objects.requireNonNull(null, "msg"); } catch (NullPointerException x) { System.out.println(x.getMessage()); } try { Integer nn = null; int bad = nn; } catch (NullPointerException x) { System.out.println("unbox"); } System.out.println(1 / 0);
    }
}
