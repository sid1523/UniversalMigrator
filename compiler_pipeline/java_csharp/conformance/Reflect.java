import java.util.*;
import java.util.concurrent.*;
/** Fields and arrays by reflection, varargs arrays, and names of classes. */
public class Reflect {
    static class Base { static int count = 7; private final String tag = "t"; protected int[] nums = {1, 2}; }
    static class Item extends Base { long id = 5; Object nothing; List<String> names = new ArrayList<>(List.of("a", "b")); transient int skipped = 3; private double unread = 2.5; }
    class Inner { int depth = 1; }
    static class Limits { static final int TOP = Integer.parseInt("9"); static final String NAME = "n".trim(); }
    enum Color { RED, GREEN }
    static void show(String label, Callable<Object> c) {
        try { Object o = c.call(); System.out.println(label + " = " + (o instanceof Object[] a ? o.getClass().getName() + Arrays.toString(a) : o)); }
        catch (Throwable t) { System.out.println(label + " ! " + t); }
    }
    @SafeVarargs static <E> E[] many(E... e) { return e; }
    public static void main(String[] args) throws Exception {
        show("many", () -> many("a", "b")); show("numbers", () -> many(1, 2)); show("mixed", () -> Reflect.<Number>many(1, 2.5)); show("none", () -> Reflect.<String>many());
        show("length", () -> java.lang.reflect.Array.getLength("no")); show("notEnum", () -> Enum.valueOf((Class) Object.class, "x"));
        show("wait", () -> { new Object().wait(5); return 0; });
        for (String n : new String[] {"[I", "[[J", "[Ljava.lang.String;", "[[LReflect$Item;", "[Lbool;", "[", "[[[L;", "[Q", "int"}) show(n, () -> Class.forName(n));
        show("get", () -> java.lang.reflect.Array.get(new int[] {4, 5}, 1)); show("getBad", () -> java.lang.reflect.Array.get("x", 1));
        show("set", () -> { Object[] a = {"x"}; java.lang.reflect.Array.set(a, 0, 3); return a; }); show("setBad", () -> { Object[] a = new String[] {"x"}; java.lang.reflect.Array.set(a, 0, 3); return a; });
        Object[] boxes = {1, 2L, (short) 3, (byte) 4, 'c', true, 1.5, 2.5f, "s", null}; Object[] arrays = {new int[1], new long[1], new short[1], new byte[1], new char[1], new boolean[1], new double[1], new float[1]};
        for (Object a : arrays) { StringBuilder b = new StringBuilder(); for (Object v : boxes) { try { java.lang.reflect.Array.set(a, 0, v); b.append(java.lang.reflect.Array.get(a, 0)).append(' '); } catch (Exception e) { b.append(e.getClass().getSimpleName()).append(':').append(e.getMessage()).append(' '); } } System.out.println(a.getClass() + " " + b); }
        show("objectFields", () -> Object.class.getDeclaredFields());
        var a1 = Base.class.getDeclaredField("nums"); var a2 = Item.class.getDeclaredField("id"); var a3 = Base.class.getDeclaredField("count"); var a4 = Base.class.getDeclaredField("tag"); a1.setAccessible(true); a2.setAccessible(true); a3.setAccessible(true); a4.setAccessible(true);
        show("fields", () -> a1 + "; " + a2 + "; " + a3 + "; " + a4 + " " + a1.equals(Base.class.getDeclaredField("nums")) + a1.equals(a2) + " " + a1.hashCode() + " " + a4.hashCode());
        show("wrong", () -> a2.get(new Base())); show("wrongFinal", () -> a4.get("x")); show("wrongArray", () -> a1.get(new int[1])); show("static", () -> a3.get(null)); show("wrongSet", () -> { a2.set(new Base(), 5L); return 0; });
        var a5 = Limits.class.getDeclaredField("TOP"); var a6 = Limits.class.getDeclaredField("NAME"); a5.setAccessible(true); a6.setAccessible(true); show("top", () -> a5.get(null)); show("setTop", () -> { a5.setInt(null, 3); return 0; }); show("setBoxed", () -> { a5.set(null, 3); return 0; }); show("setName", () -> { a6.set(null, "z"); return 0; }); show("setNull", () -> { a6.set(null, null); return 0; });
        show("super", () -> new int[0].getClass().getSuperclass() + " " + new Item[0].getClass().getSuperclass());
        for (String n : new String[] {"java.lang.String][", "a b", ""}) show("bad", () -> Class.forName(n));
        show("final", () -> { Base b = new Item(); var f = Base.class.getDeclaredField("nums"); f.setAccessible(true); f.set(b, new int[] {9}); return b.nums[0]; });
        ExecutorService pool = Executors.newFixedThreadPool(2); Future<Integer> f = pool.submit(() -> 42); show("future", () -> f.get(5, TimeUnit.SECONDS)); pool.shutdown(); show("ended", () -> pool.awaitTermination(5, TimeUnit.SECONDS));
    }
    static class Inner2 { int v; String unused = "u"; Inner2(int v) { this.v = v; } }
}
