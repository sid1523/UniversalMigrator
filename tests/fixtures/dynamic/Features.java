import java.util.*;
import java.util.function.*;
import java.util.stream.*;

public class Features {
    interface Shape { double area(); default String describe() { return getClass().getSimpleName() + " " + String.format("%.2f", area()); } }
    record Circle(double r) implements Shape { public double area() { return Math.PI * r * r; } }
    record Rect(int w, int h) implements Shape {
        Rect { if (w < 0) throw new IllegalArgumentException("negative: " + w); }
        public double area() { return w * h; }
    }
    enum Op implements IntBinaryOperator {
        ADD("+") { public int applyAsInt(int a, int b) { return a + b; } },
        MUL("*") { public int applyAsInt(int a, int b) { return a * b; } };
        final String sign;
        Op(String s) { sign = s; }
    }
    enum Color { RED, GREEN, BLUE; Color next() { return values()[(ordinal() + 1) % values().length]; } }
    static abstract class Animal {
        protected String name; private static int made = 0; final int id;
        Animal(String name) { this.name = name; id = ++made; init(); }
        void init() { System.out.println("init " + name); }
        abstract String sound();
        public String toString() { return name + "#" + id + ":" + sound(); }
    }
    static class Dog extends Animal {
        int age = 3;
        Dog(String n) { super(n); }
        void init() { System.out.println("dog init age=" + age); }
        String sound() { return "Woof"; }
    }
    static class Puppy extends Dog { Puppy() { super("pup"); age++; } String sound() { return super.sound().toLowerCase() + age; } }
    static class Box<T extends Comparable<T>> {
        private final List<T> items = new ArrayList<>();
        void add(T t) { items.add(t); }
        T max() { T m = null; for (T t : items) if (m == null || t.compareTo(m) > 0) m = t; return m; }
    }
    class Inner { int v = base * 2; int sum() { return v + base; } }
    int base = 21;
    static class MyEx extends Exception { final int code; MyEx(String m, int code) { super(m); this.code = code; } }
    static class Res implements AutoCloseable { String n; Res(String n) { this.n = n; System.out.println("open " + n); } public void close() { System.out.println("close " + n); } }
    static int over(int x) { return 1; } static int over(long x) { return 2; } static int over(Integer x) { return 3; } static int over(Object x) { return 4; } static int over(double x) { return 5; }
    static int sum(int... xs) { int s = 0; for (int x : xs) s += x; return s; }
    static int f(int n) throws MyEx { try { if (n == 0) throw new MyEx("zero", 7); return 10 / (n - 1); } catch (ArithmeticException e) { System.out.println(e.getMessage()); return -1; } finally { System.out.println("fin " + n); } }
    static <T, R> List<R> map(List<T> l, Function<? super T, ? extends R> f) { List<R> r = new ArrayList<>(); for (T t : l) r.add(f.apply(t)); return r; }
    static int counter; static int tick() { return counter++; }

    public static void main(String[] args) throws Exception {
        int i = Integer.MAX_VALUE; i++; System.out.println(i + " " + (i - 1) + " " + (7 / -2) + " " + (-7 % 3) + " " + (-17 >> 2) + " " + (-17 >>> 28) + " " + (1 << 33));
        long l = 1L << 40; l *= 1000003; System.out.println(l + " " + (l ^ 0xFFFFL) + " " + (l >>> 3) + " " + (int) l + " " + Long.MAX_VALUE + " " + (Long.MIN_VALUE - 1) + " " + (~l & 255));
        byte b = (byte) 200; short sh = (short) 70000; char c = 'a'; c += 2; c++; System.out.println(b + " " + sh + " " + c + (char) (c + 1) + (c + 1) + " " + (int) c);
        double d = 0.1 + 0.2; float fl = 1.1f * 3; System.out.println(d + " " + fl + " " + (float) d + " " + 1e10 + " " + 100.0 + " " + 1.0E-5 + " " + (int) 3.99e20 + " " + (long) -2.5 + " " + 5 / 2.0 + " " + 1.0f);
        System.out.println(over(1) + "" + over(1L) + over((Integer) 1) + over("s") + over('c') + over(1.5f) + " " + sum() + sum(1, 2, 3));
        Object o = 'x'; Object p = 3.0; Object q = 5L; System.out.println(o + " " + p + " " + q + " " + (o instanceof Character) + (p instanceof Double) + (q instanceof Integer) + " " + o.getClass().getName());
        Integer a1 = 1000; int a2 = 1000; System.out.println((a1 == a2) + " " + a1.equals(1000) + " " + a1.hashCode() + " " + "hello".hashCode() + " " + Double.hashCode(1.5) + " " + Long.hashCode(1L << 33) + " " + Objects.hash(1, "a", 'c', 2.5) + " " + List.of(1, 2).hashCode() + " " + Boolean.hashCode(true));
        for (Shape s : List.of(new Circle(1.5), new Rect(2, 3))) System.out.println(s + " " + s.describe() + " " + s.equals(new Rect(2, 3)));
        System.out.println(new Rect(2, 3).hashCode() + " " + new Circle(2).hashCode());
        for (Op op : Op.values()) System.out.println(op + op.sign + op.applyAsInt(6, 7) + " " + op.getDeclaringClass().getSimpleName());
        Color col = Color.valueOf("BLUE"); System.out.println(col.next() + " " + col.compareTo(Color.RED));
        switch (col) { case RED: System.out.println("r"); case BLUE: System.out.println("b"); default: System.out.println("fall"); }
        int days = switch (col) { case RED, GREEN -> 1; case BLUE -> { int t = 5; yield t * 2; } }; System.out.println(days);
        String word = "two"; switch (word) { case "one" -> System.out.println(1); case "two" -> System.out.println(2); default -> System.out.println("?"); }
        System.out.println(new Dog("rex") + " " + new Puppy());
        Box<String> bx = new Box<>(); bx.add("pear"); bx.add("zoo"); bx.add("apple"); System.out.println(bx.max());
        Features ft = new Features(); Features.Inner in = ft.new Inner(); ft.base = 1; System.out.println(in.sum());
        try { f(0); } catch (MyEx e) { System.out.println(e.getMessage() + e.code + " " + e); } System.out.println(f(1)); System.out.println(f(3));
        try (Res r1 = new Res("a"); Res r2 = new Res("b")) { System.out.println("body"); throw new IllegalStateException("x"); } catch (IllegalStateException | IllegalArgumentException e) { System.out.println("caught " + e.getMessage()); }
        try { Object s = "str"; Integer n = (Integer) s; } catch (ClassCastException e) { System.out.println("cce"); }
        try { int[] arr = new int[2]; arr[2] = 1; } catch (ArrayIndexOutOfBoundsException e) { System.out.println(e.getMessage()); }
        try { String s = null; s.length(); } catch (NullPointerException e) { System.out.println("npe"); }
        try { List.of(1).add(2); } catch (UnsupportedOperationException e) { System.out.println("uoe " + e.getMessage()); }
        try { Integer.parseInt("12x"); } catch (NumberFormatException e) { System.out.println(e.getMessage()); }
        Map<String, Integer> m = new HashMap<>(); for (String w : "the quick brown fox jumps over the lazy dog the end".split(" ")) m.merge(w, 1, Integer::sum); System.out.println(m);
        Map<Integer, String> tm = new TreeMap<>(Comparator.reverseOrder()); for (int k = 0; k < 5; k++) tm.put(k * k % 7, "v" + k); System.out.println(tm);
        for (Map.Entry<String, Integer> e : m.entrySet()) if (e.getValue() > 1) System.out.println(e.getKey() + "=" + e.getValue());
        List<Integer> li = new ArrayList<>(List.of(5, 3, 8, 1)); li.remove(1); li.remove(Integer.valueOf(8)); li.add(0, 42); Collections.sort(li); System.out.println(li + " " + li.indexOf(42));
        Iterator<Integer> it = li.iterator(); while (it.hasNext()) if (it.next() == 5) it.remove(); System.out.println(li);
        System.out.println(IntStream.rangeClosed(1, 5).map(x -> x * x).sum() + " " + Stream.of("b", "a", "c").sorted(Comparator.reverseOrder()).collect(Collectors.joining(",", "[", "]")) + " " + IntStream.range(0, 4).mapToObj(x -> "n" + x).collect(Collectors.toList()));
        System.out.println(Stream.of("aa", "b", "cc", "ddd").collect(Collectors.groupingBy(String::length, TreeMap::new, Collectors.counting())) + " " + Stream.of(1, 2, 3, 4).filter(x -> x % 2 == 0).mapToInt(Integer::intValue).average().getAsDouble());
        Supplier<List<String>> sup = ArrayList::new; List<String> sl = sup.get(); sl.add("z"); BiFunction<Integer, Integer, Integer> add = (x, y) -> x + y; System.out.println(sl + " " + add.andThen(x -> x * 2).apply(3, 4)); Runnable r = () -> System.out.println("run " + days); r.run();
        StringBuilder sb = new StringBuilder(); for (char ch = 'a'; ch < 'f'; ch++) sb.append(ch).append(ch - 'a'); sb.insert(0, 1.5).reverse().setCharAt(0, '#'); System.out.println(sb + " " + sb.length());
        System.out.println(String.format("%5d|%-5s|%05.1f|%x|%,d|%s|%c|%b|%e", 42, "ab", 3.14159, 255, 1234567, List.of(1), 'q', true, 12345.678));
        int[][] grid = new int[3][4]; grid[1][2] = 7; grid[1][2] += 3; grid[tick()][tick()]++; grid[2][0]--; System.out.println(Arrays.deepToString(grid) + counter + " " + Arrays.toString(new double[]{1, 2.5}) + Arrays.toString(new char[]{'a'}) + Arrays.asList(1, 2));
        int x = 5; x += 3.7; x <<= 2; x ^= 3; int y = x++ + ++x; System.out.println(x + " " + y); long z = 5; z += 2.9; z /= 2; System.out.println(z); String str = "a"; str += 1; str += 'c'; str += 2.0; str += null; System.out.println(str);
        outer: for (int k = 0; k < 3; k++) for (int n = 0; n < 3; n++) { if (n == 2) continue outer; if (k == 2) break outer; System.out.print(k + "" + n + " "); } System.out.println();
        Object obj = "pattern"; if (obj instanceof String s && s.length() > 3) System.out.println(s.toUpperCase()); System.out.println("""
            text "block"
              two""");
        List<Runnable> rs = new ArrayList<>(); for (int k = 0; k < 3; k++) { int kk = k; rs.add(new Runnable() { int n = kk * 10; public void run() { System.out.print(n + kk + " "); } }); } rs.forEach(Runnable::run); System.out.println();
        Random rnd = new Random(42); System.out.println(rnd.nextInt(100) + " " + rnd.nextInt() + " " + rnd.nextDouble() + " " + rnd.nextLong() + " " + rnd.nextBoolean() + " " + rnd.nextGaussian());
        System.out.println("a,b,,c,,".split(",").length + " " + "x1y22z".replaceAll("[0-9]+", "<$0>") + " " + "Hello".chars().filter(Character::isUpperCase).count() + " " + "  t ".trim() + "|" + "abc".compareTo("abd") + " " + "b".repeat(3) + " " + String.join("-", List.of("p", "q")) + " " + "hello".indexOf('l') + "hello".charAt(1) + ('a' + 1) + (char) 98);
        PriorityQueue<int[]> pq = new PriorityQueue<>((u, v) -> u[1] - v[1]); pq.add(new int[]{1, 9}); pq.add(new int[]{2, 3}); System.out.println(pq.poll()[0] + " " + Optional.of(3).map(t -> t + 1).orElse(0) + " " + Optional.empty()); Deque<Integer> dq = new ArrayDeque<>(); dq.push(1); dq.addLast(2); System.out.println(dq.pop() + "" + dq);
        System.out.println(map(List.of("a", "bb"), String::length) + " " + Math.round(2.5) + Math.round(-2.5) + " " + Math.floorMod(-3, 5) + " " + Math.abs(-2.5) + " " + Math.max(1, 2L) + " " + Integer.toBinaryString(-8 >>> 28) + " " + Long.toHexString(-1L) + " " + Integer.bitCount(255) + " " + (0.0 == -0.0) + " " + Double.compare(0.0, -0.0) + " " + Double.NaN);
        throw new IllegalStateException("done");
    }
}
