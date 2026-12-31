import java.lang.annotation.*;
import java.lang.reflect.*;
import java.util.*;
import java.util.concurrent.Callable;
/** Methods by reflection: what is found, in which class, and what calling it does. */
public class Methods {
    @Retention(RetentionPolicy.RUNTIME) public @interface Mark { }
    public interface Shape<T> { T area(T scale); default String label() { return "shape " + kind(); } String kind(); static int count() { return 3; } }
    public interface Named { default String label() { return "named"; } String name(); }
    public static class Base implements Named {
        public String name() { return "base"; } public Object self() { return this; } protected int hidden() { return 1; } private int secret(int x) { return x * 2; } public static String stat(String s) { return "base " + s; } public void put(Object o) { System.out.println("object " + o); }
    }
    public static class Item extends Base implements Shape<Integer>, Comparable<Item> {
        public int n; public Item() { } public Item(int n) { this.n = n; }
        @Mark public Integer area(Integer scale) { return n * scale; } public String kind() { return "item"; } @Override public String label() { return "item!"; } @Override public Item self() { return this; } @Override public int compareTo(Item o) { return n - o.n; } @Override @Deprecated public String name() { return "item" + n; }
        public void put(Object o) { System.out.println("item " + o); } public void put(String o) { System.out.println("string " + o); } public void put(Integer o) { System.out.println("integer " + o); } public void put(int o) { System.out.println("int " + o); } public void put(double o) { System.out.println("double " + o); } public void put(long... o) { System.out.println("longs " + o.length); }
        public static String stat(String s) { return "item " + s; } public final int fail(int x) throws java.io.IOException, IllegalStateException { if (x > 1) throw new java.io.IOException("x" + x); return 10 / x; } public byte small(byte b, short s, char c, boolean z, float f, long l) { return (byte) (b + s + c + (z ? 1 : 0) + f + l); } public void nothing() { }
        public int[] array(int[][] a, String[] s) { return a[s.length]; }
    }
    public static class Sub extends Item { }
    static class Quiet { public String said() { return "quiet"; } } public static class Loud extends Quiet { }
    public static abstract class Half implements Shape<String> { public String kind() { return "half"; } }
    public static class Whole extends Half { public String area(String s) { return s + s; } }
    enum Color { RED { @Override int v() { return 1; } }, GREEN; int v() { return 2; } }
    record Pair(int a, String b) { String both() { return a + b; } }
    static void show(String label, Callable<Object> c) {
        try { Object o = c.call(); System.out.println(label + " = " + (o instanceof int[] a ? Arrays.toString(a) : o)); }
        catch (InvocationTargetException t) { System.out.println(label + " ! " + t + " <- " + t.getCause()); }
        catch (Throwable t) { System.out.println(label + " ! " + t); }
    }
    static void list(String label, Method[] all) {
        List<String> r = new ArrayList<>(); for (Method m : all) r.add(m + " " + m.getModifiers() + (m.isBridge() ? " bridge" : "") + (m.isSynthetic() ? " synthetic" : "") + (m.isDefault() ? " default" : "") + (m.isVarArgs() ? " varargs" : "") + (m.isAnnotationPresent(Mark.class) ? " marked" : "") + (m.isAnnotationPresent(Deprecated.class) ? " deprecated" : ""));
        Collections.sort(r); System.out.println(label + " " + r.size()); for (String s : r) System.out.println("  " + s);
    }
    public static void main(String[] args) throws Exception {
        for (Class<?> c : new Class<?>[] {Shape.class, Named.class, Base.class, Item.class, Sub.class, Quiet.class, Loud.class, Half.class, Whole.class, Color.class, Pair.class, int.class, int[].class}) { list("declared " + c.getSimpleName(), c.getDeclaredMethods()); list("open " + c.getSimpleName(), c.getMethods()); }
        Item i = new Item(4);
        for (Class<?>[] p : new Class<?>[][] {{Object.class}, {String.class}, {Integer.class}, {int.class}, {double.class}, {long[].class}, {Number.class}, {null}, {}}) show("put " + Arrays.toString(p), () -> Item.class.getMethod("put", p).toString());
        for (Object o : new Object[] {"s", 5, 5L, 'c', (short) 2, (byte) 3, 2.5f, 1.5, true, null}) for (Class<?> p : new Class<?>[] {Object.class, String.class, Integer.class, int.class, double.class}) show("call " + p.getSimpleName() + " " + o, () -> Item.class.getMethod("put", p).invoke(i, o));
        show("longs", () -> Item.class.getMethod("put", long[].class).invoke(i, new long[] {1, 2})); show("self", () -> Item.class.getMethod("self").getReturnType()); show("inherited", () -> Sub.class.getMethod("self")); show("virtual", () -> Base.class.getMethod("name").invoke(i)); show("default", () -> Shape.class.getMethod("label").invoke(new Whole())); show("interface", () -> Named.class.getMethod("name").invoke(i));
        show("bridge", () -> Item.class.getMethod("area", Object.class).invoke(i, 3)); show("bridge2", () -> Item.class.getMethod("compareTo", Object.class).invoke(i, new Item(1))); show("abstract", () -> Shape.class.getMethod("area", Object.class).invoke(new Whole(), "z"));
        show("static", () -> Item.class.getMethod("stat", String.class).invoke(null, "a") + " " + Base.class.getMethod("stat", String.class).invoke(i, "b") + " " + Shape.class.getMethod("count").invoke(null)); show("static2", () -> Item.class.getMethod("count")); show("static3", () -> Sub.class.getMethod("stat", String.class).getDeclaringClass());
        show("fail0", () -> Item.class.getMethod("fail", int.class).invoke(i, 0)); show("fail2", () -> Item.class.getMethod("fail", int.class).invoke(i, 2)); show("fail1", () -> Item.class.getMethod("fail", int.class).invoke(i, 1)); show("throws", () -> Arrays.toString(Item.class.getMethod("fail", int.class).getExceptionTypes()));
        Method small = Item.class.getMethod("small", byte.class, short.class, char.class, boolean.class, float.class, long.class); show("small", () -> small.invoke(i, (byte) 1, (byte) 2, 'a', true, 3L, 4)); show("small2", () -> small.invoke(i, 1, (byte) 2, 'a', true, 3L, 4)); show("small3", () -> small.invoke(i, (byte) 1, (byte) 2, 'a', true, 3L)); show("small4", () -> small.invoke(i)); show("nothing", () -> Item.class.getMethod("nothing").invoke(i, (Object[]) null));
        show("array", () -> Item.class.getMethod("array", int[][].class, String[].class).invoke(i, new int[][] {{1}, {2, 3}}, new String[] {"q"})); show("receiver", () -> Item.class.getMethod("kind").invoke("no")); show("receiver0", () -> { try { return Item.class.getMethod("kind").invoke(null); } catch (NullPointerException e) { return "null"; } });
        Method secret = Base.class.getDeclaredMethod("secret", int.class); secret.setAccessible(true); show("secret", () -> secret.invoke(i, 21)); show("noSecret", () -> Item.class.getDeclaredMethod("secret", int.class)); show("notOpen", () -> Base.class.getMethod("hidden")); show("missing", () -> Item.class.getMethod("nope", int.class, String[].class)); show("missing2", () -> int.class.getMethod("nope"));
        show("equal", () -> Item.class.getMethod("self").equals(Sub.class.getMethod("self")) + " " + Item.class.getMethod("self").equals(Base.class.getMethod("self")) + " " + Item.class.getMethod("self").hashCode());
        show("notes", () -> Item.class.getMethod("kind").getAnnotation(Mark.class) + " " + Item.class.getField("n").getAnnotation(Deprecated.class)); show("types", () -> Arrays.toString(Item.class.getMethod("small", byte.class, short.class, char.class, boolean.class, float.class, long.class).getGenericParameterTypes()));
        show("object", () -> Object.class.getMethod("toString").invoke("text") + " " + Object.class.getMethod("hashCode").invoke("text") + " " + Object.class.getMethod("equals", Object.class).invoke("a", "a") + " " + Item.class.getMethod("getClass").invoke(i));
        show("text", () -> String.class.getMethod("concat", String.class)); show("array2", () -> int[].class.getMethod("getClass").invoke(new int[1])); Method v = Color.class.getDeclaredMethod("valueOf", String.class); v.setAccessible(true); show("enum", () -> v.invoke(null, "GREEN")); show("enum2", () -> v.invoke(null, "BLUE"));
        Method both = Pair.class.getDeclaredMethod("both"), a = Pair.class.getDeclaredMethod("a"); both.setAccessible(true); a.setAccessible(true); show("record", () -> both.invoke(new Pair(1, "x")) + " " + a.invoke(new Pair(7, "x")));
    }
}
