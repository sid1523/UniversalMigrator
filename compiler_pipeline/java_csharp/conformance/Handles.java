import java.lang.invoke.*;
import java.lang.reflect.*;
import java.util.*;
import java.util.concurrent.Callable;
import java.util.function.*;
public class Handles {
    public static class Checked extends Exception { public Checked(String s) { super(s); } }
    public interface Risky<T, R, E extends Throwable> { R run(T t) throws E; default String twice(T t) throws E { return run(t) + "," + run(t); } }
    public interface Sum { int of(int a, int b); }
    public interface Three { Object of(Object a, Object b, Object c); }
    public interface Note { void tell(String s); }
    public static class Item {
        final int n; public Item(int n) { this.n = n; }
        public String name() { return "item" + n; } public int size() { return n; } public String join(String s) { return s + n; } public int add(int k) { return n + k; } public double half(double d) { return d / n; }
        public boolean big() { return n > 3; } public void check(String s) { System.out.println("check " + s + n); } public String fail(String s) throws Checked { throw new Checked(s); } public String crash(String s) { throw new IllegalStateException(s); }
        public static String of(String s) { return "of " + s; } public static int plus(int a, int b) { return a + b; } public static void print(String s) { System.out.println("print " + s); } public static Long count() { return 7L; }
    }
    static class Hidden { int twice(int n) { return 2 * n; } public String all(String a, String... b) { return a + b.length + String.join("/", b); } private static String own(Object o) { return "own " + o; } }
    static void show(String label, Callable<Object> c) { try { System.out.println(label + " = " + c.call()); } catch (Throwable t) { System.out.println(label + " ! " + t.getClass().getName() + (t instanceof UndeclaredThrowableException ? " <- " + t.getCause() : t instanceof NullPointerException || t.getMessage().contains("cannot be cast") ? "" : " " + t.getMessage())); } }
    static MethodHandle of(String n, Class<?>... p) throws Exception { return MethodHandles.lookup().unreflect(Item.class.getMethod(n, p)); }
    @SuppressWarnings({"unchecked", "rawtypes"})
    public static void main(String[] args) throws Exception {
        Item i = new Item(4); Function f = MethodHandleProxies.asInterfaceInstance(Function.class, of("name")); BiFunction g = MethodHandleProxies.asInterfaceInstance(BiFunction.class, of("join", String.class)), h = MethodHandleProxies.asInterfaceInstance(BiFunction.class, of("add", int.class)), d = MethodHandleProxies.asInterfaceInstance(BiFunction.class, of("half", double.class));
        System.out.println(of("name") + " " + of("add", int.class) + " " + of("print", String.class)); show("name", () -> f.apply(i)); show("andThen", () -> f.andThen(x -> x + "!").apply(i)); show("wrong", () -> f.apply("text")); show("null", () -> f.apply(null)); show("join", () -> g.apply(i, "a")); show("joinNull", () -> g.apply(i, null)); show("joinWrong", () -> g.apply(i, 5));
        show("add", () -> h.apply(i, 5)); show("addShort", () -> h.apply(i, (short) 5)); show("addLong", () -> h.apply(i, 5L)); show("addFlag", () -> h.apply(i, true)); show("addChar", () -> h.apply(i, 'a')); show("halfLong", () -> d.apply(i, 3L)); show("addText", () -> h.apply(i, "5")); show("addNull", () -> h.apply(i, null)); show("half", () -> d.apply(i, 3)); show("half2", () -> d.apply(i, 3.0));
        Predicate p = MethodHandleProxies.asInterfaceInstance(Predicate.class, of("big")); show("big", () -> p.test(i) + " " + p.negate().test(i)); ToIntFunction s = MethodHandleProxies.asInterfaceInstance(ToIntFunction.class, of("size")); show("size", () -> s.applyAsInt(i));
        Supplier c = MethodHandleProxies.asInterfaceInstance(Supplier.class, of("count")); show("count", c::get); Sum sum = MethodHandleProxies.asInterfaceInstance(Sum.class, of("plus", int.class, int.class)); show("sum", () -> sum.of(3, 4)); Note note = MethodHandleProxies.asInterfaceInstance(Note.class, of("print", String.class)); note.tell("x"); note.tell(null);
        BiConsumer check = MethodHandleProxies.asInterfaceInstance(BiConsumer.class, of("check", String.class)); check.accept(i, "c"); BiConsumer drop = MethodHandleProxies.asInterfaceInstance(BiConsumer.class, of("join", String.class)); drop.accept(i, "c"); show("void", () -> ((BiFunction) MethodHandleProxies.asInterfaceInstance(BiFunction.class, of("check", String.class))).apply(i, "v"));
        BiFunction fail = MethodHandleProxies.asInterfaceInstance(BiFunction.class, of("fail", String.class)), crash = MethodHandleProxies.asInterfaceInstance(BiFunction.class, of("crash", String.class)); show("fail", () -> fail.apply(i, "f")); show("crash", () -> crash.apply(i, "k"));
        Risky<String, String, Throwable> risky = MethodHandleProxies.asInterfaceInstance(Risky.class, of("of", String.class)); show("risky", () -> { try { return risky.run("r") + " " + risky.twice("t"); } catch (Throwable t) { return t; } });
        show("count1", () -> MethodHandleProxies.asInterfaceInstance(Supplier.class, of("name"))); show("notInterface", () -> MethodHandleProxies.asInterfaceInstance(Item.class, of("name"))); show("nullHandle", () -> MethodHandleProxies.asInterfaceInstance(Supplier.class, null)); show("nullMethod", () -> MethodHandles.lookup().unreflect(null));
        Hidden q = new Hidden(); Method twice = Hidden.class.getDeclaredMethod("twice", int.class), own = Hidden.class.getDeclaredMethod("own", Object.class), all = Hidden.class.getMethod("all", String.class, String[].class); show("twice", () -> twice.invoke(q, 4)); show("own", () -> own.invoke(null, 4));
        BiFunction t2 = MethodHandleProxies.asInterfaceInstance(BiFunction.class, MethodHandles.lookup().unreflect(twice)); show("t2", () -> t2.apply(q, 8)); Function o2 = MethodHandleProxies.asInterfaceInstance(Function.class, MethodHandles.lookup().unreflect(own)); show("o2", () -> o2.apply("z"));
        BiFunction a0 = MethodHandleProxies.asInterfaceInstance(BiFunction.class, MethodHandles.lookup().unreflect(all)); show("a0", () -> a0.apply(q, "s")); Three a1 = MethodHandleProxies.asInterfaceInstance(Three.class, MethodHandles.lookup().unreflect(all)); show("a1", () -> a1.of(q, "s", "t")); show("a1 wrong", () -> a1.of(q, "s", 5)); show("a1 array", () -> a1.of(q, "s", new String[] {"t"}));
        System.out.println(f.equals(f) + " " + f.equals(g) + " " + !f.toString().isEmpty() + " " + (f.hashCode() == f.hashCode()));
    }
}
