import java.util.*;
import java.util.function.*;

public class Gen {
    static class Tree<T extends Comparable<? super T>> implements Iterable<T> {
        private class N { T v; N l, r; int h = 1; N(T v) { this.v = v; } }
        private N root; private int size; private int mod;
        private int h(N n) { return n == null ? 0 : n.h; }
        private void up(N n) { n.h = 1 + Math.max(h(n.l), h(n.r)); }
        private N rotR(N y) { N x = y.l; y.l = x.r; x.r = y; up(y); up(x); return x; }
        private N rotL(N x) { N y = x.r; x.r = y.l; y.l = x; up(x); up(y); return y; }
        private N ins(N n, T v) { if (n == null) { size++; return new N(v); } int c = v.compareTo(n.v); if (c < 0) n.l = ins(n.l, v); else if (c > 0) n.r = ins(n.r, v); else return n; up(n); int b = h(n.l) - h(n.r); if (b > 1) { if (v.compareTo(n.l.v) > 0) n.l = rotL(n.l); return rotR(n); } if (b < -1) { if (v.compareTo(n.r.v) < 0) n.r = rotR(n.r); return rotL(n); } return n; }
        Tree<T> add(T v) { root = ins(root, v); mod++; return this; }
        @SafeVarargs static <E extends Comparable<? super E>> Tree<E> of(E... es) { Tree<E> t = new Tree<>(); for (E e : es) t.add(e); return t; }
        public Iterator<T> iterator() { return new Iterator<T>() { final Deque<N> st = new ArrayDeque<>(); final int expect = mod; { push(root); } void push(N n) { for (; n != null; n = n.l) st.push(n); } @Override public boolean hasNext() { return !st.isEmpty(); } @Override public T next() { if (mod != expect) throw new ConcurrentModificationException(); N n = st.pop(); push(n.r); return n.v; } }; }
        <R extends Comparable<? super R>> Tree<R> map(Function<? super T, ? extends R> f) { Tree<R> t = new Tree<>(); for (T x : this) t.add(f.apply(x)); return t; }
    }
    static class Cache<K, V> { private final Function<K, V> load; private final Map<K, V> m = new HashMap<>(); int miss; Cache(Function<K, V> f) { load = f; } V get(K k) { V v = m.get(k); if (v == null) { miss++; v = load.apply(k); m.put(k, v); } return v; } }
    interface Shape { double area(); default String info() { return getClass().getSimpleName() + "@" + area(); } static Shape unit() { return () -> 1.0; } }
    record Sq(double s) implements Shape { public double area() { return s * s; } }
    record Rect(int w, int h) implements Shape, Comparable<Rect> { static int made; Rect { made++; } Rect(int s) { this(s, s); } public double area() { return w * h; } public int compareTo(Rect o) { return Integer.compare(w * h, o.w * o.h); } Rect grow() { return new Rect(w + 1, h + 1); } }
    static abstract class Animal { protected String name; static int count; Animal(String n) { name = n; count++; } abstract String sound(); public String toString() { return name + " says " + sound(); } }
    static class Dog extends Animal { Dog() { this("dog"); } Dog(String n) { super(n); } String sound() { return "woof"; } }
    static class Puppy extends Dog { Puppy() { super("pup"); } @Override String sound() { return super.sound() + "!"; } void rename(String name) { this.name = name; } }
    static int over(Object o) { return 1; } static int over(String s) { return 2; } static int over(int i) { return 3; } static int over(long l) { return 4; } static int over(Integer i) { return 5; } static int over(double d) { return 6; } static int over(char c) { return 7; }
    static <T> void swap(T[] a, int i, int j) { T t = a[i]; a[i] = a[j]; a[j] = t; }
    static double avg(Collection<? extends Number> c) { double s = 0; for (Number n : c) s += n.doubleValue(); return c.isEmpty() ? 0 : s / c.size(); }
    public static void main(String[] args) {
        Tree<Integer> t = Tree.of(5, 2, 9, 1, 7, 3, 8, 6, 4, 5); StringBuilder sb = new StringBuilder(); for (int x : t) sb.append(x); System.out.println(sb + " " + t.size + " " + t.root.h + " " + t.root.v);
        for (String s : t.map(i -> "n" + i * 7)) System.out.print(s + " "); System.out.println(); try { for (Integer i : t) t.add(i + 100); } catch (ConcurrentModificationException e) { System.out.println("cme"); }
        Cache<Integer, String> c = new Cache<>(k -> "v" + k); c.get(1); c.get(1); c.get(2); System.out.println(c.miss + c.get(2));
        System.out.println(new Sq(1.5).info() + " " + Shape.unit().area() + " " + new Rect(3).grow() + " " + Rect.made + " " + new Rect(2, 3).compareTo(new Rect(6, 1)) + " " + new Rect(1, 2).equals(new Rect(1, 2)) + " " + new Sq(2.0).hashCode());
        Animal[] as = {new Dog(), new Puppy(), new Dog("rex") { @Override String sound() { return "anon"; } }}; ((Puppy) as[1]).rename("p2"); for (Animal a : as) System.out.println(a); System.out.println(Animal.count + " " + (as[1] instanceof Dog) + " " + as[0].getClass().getName());
        byte by = 1; short sh = 2; long l = 3; float fl = 1f; Object o = 5; System.out.println("" + over(by) + over(sh) + over(5) + over(l) + over(fl) + over('c') + over("s") + over(o) + over(Integer.valueOf(3)) + over((Object) "s"));
        String[] ss = {"a", "b", "c"}; swap(ss, 0, 2); System.out.println(String.join("", ss) + " " + avg(List.of(1, 2.5, 3L)) + " " + avg(new ArrayList<Integer>()));
        BinaryOperator<Integer> gcd = new BinaryOperator<>() { public Integer apply(Integer a, Integer b) { return b == 0 ? a : this.apply(b, a % b); } }; System.out.println(gcd.apply(84, 36)); UnaryOperator<String> up = String::toUpperCase; System.out.println(up.andThen(s -> s + s.length()).apply("abc"));
        int x = 0; x += x++ + ++x; int y = x-- - --x; System.out.println(x + " " + y); final int[] fib = new int[10]; IntUnaryOperator[] f = new IntUnaryOperator[1]; f[0] = n -> n < 2 ? n : fib[n] != 0 ? fib[n] : (fib[n] = f[0].applyAsInt(n - 1) + f[0].applyAsInt(n - 2)); System.out.println(f[0].applyAsInt(9) + Arrays.toString(fib));
        Object[] objs = {1, 'a', "s", 2.0, 3L, null, new int[0], Kind.B}; int h = 0; for (Object q : objs) h = 31 * h + (q instanceof Number n ? n.intValue() : q instanceof Kind k ? k.ordinal() : q == null ? -1 : 9); System.out.println(h);
        Iterator<Map.Entry<Kind, String>> it = new TreeMap<>(Map.of(Kind.C, "c", Kind.A, "a")).entrySet().iterator(); while (it.hasNext()) { Map.Entry<Kind, String> e = it.next(); System.out.print(e.getKey().next() + e.getValue() + " "); } System.out.println(Kind.valueOf("B").compareTo(Kind.C) + " " + EnumSet.range(Kind.A, Kind.B) + EnumSet.complementOf(EnumSet.of(Kind.A)));
    }
    enum Kind { A, B, C; Kind next() { return values()[(ordinal() + 1) % values().length]; } }
}
