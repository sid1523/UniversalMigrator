import java.util.*;
import java.util.function.*;
/** The twelve programs of the original feature battery. */
class Basics {
    interface Shape { int area(); }
    static class Sq implements Shape { int s; Sq(int s) { this.s = s; } public int area() { return s * s; } }
    static abstract class A { abstract int f(); int run() { return f() + 1; } }
    static class B extends A { int f() { return 41; } }
    static class Box<T> { T v; Box(T v) { this.v = v; } T get() { return v; } }
    enum C { R, G, B }
    static int f(int x) { return x + 1; }
    static String f(String s) { return s + s; }
    public static void main(String[] args) {
        int x = Integer.MAX_VALUE; x += 1; System.out.println(x);
        Shape s = new Sq(3); System.out.println(s.area());
        A a = new B(); System.out.println(a.run());
        Box<Integer> b = new Box<>(5); System.out.println(b.get());
        Map<String, Integer> m = new HashMap<>(); m.put("a", 1); m.put("a", m.get("a") + 1); System.out.println(m.get("a"));
        System.out.println(List.of(1, 2, 3, 4).stream().filter(q -> q % 2 == 0).mapToInt(q -> q * q).sum());
        Function<Integer, Integer> fn = q -> q + 1; System.out.println(fn.apply(4));
        StringBuilder sb = new StringBuilder(); for (int i = 0; i < 3; i++) sb.append(i); System.out.println(sb.reverse().toString());
        try { int[] z = new int[1]; z[2] = 1; } catch (ArrayIndexOutOfBoundsException e) { System.out.println("oob"); } finally { System.out.println("fin"); }
        System.out.println(f(1)); System.out.println(f("a"));
        C c = C.G; System.out.println(c.ordinal()); System.out.println(c);
        System.out.println(-8 >>> 28); System.out.println((byte) 200);
    }
}
