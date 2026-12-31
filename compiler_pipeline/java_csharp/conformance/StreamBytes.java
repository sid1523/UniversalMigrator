import java.io.*;
import java.math.*;
import java.util.*;

/** The exact bytes of object streams, the computed serialVersionUIDs, and what is left when a class reads less than it wrote. */
public class StreamBytes {
    interface Shape extends Serializable { int SIDES = 4; default int sides() { return SIDES; } }
    static class Point implements Serializable, Comparable<Point> {
        int x, y; protected String tag = "p"; private transient int seen; static final int LIMIT = 9; static int made; volatile long when;
        Point(int x, int y) { this.x = x; this.y = y; made++; }
        public int compareTo(Point o) { return x - o.x; } synchronized void move(int... by) { x += by[0]; } private void hide() { }
    }
    static final class Square extends Point implements Shape { static { made = 5; } CharSequence name = "sq"; Comparable<?> rank = "r"; Serializable any = new int[] {1}; Object[] more = {"a", null}; int[][] grid = {{1, 2}, {3}}; Square() { super(1, 2); } }
    static class Asserts implements Serializable { int a = 1; int twice(int v) { assert v > 0; Runnable r = () -> System.out.println(a); return v * 2; } }
    static abstract class Generic<T extends Number> implements Serializable { T value; abstract T get(); }
    static class IntGeneric extends Generic<Integer> { IntGeneric(int v) { value = v; } Integer get() { return value; } }
    class Inner implements Serializable { int in = 3; }
    enum Color { RED { @Override int code() { return 1; } }, GREEN; int code() { return 2; } }
    static class NoMaker { int n; NoMaker(int n) { this.n = n; } }
    static class Orphan extends NoMaker implements Serializable { Orphan() { super(1); } }
    static class Unread implements Serializable {
        private static final long serialVersionUID = 1; int kept = 7;
        private void writeObject(ObjectOutputStream out) throws IOException { out.defaultWriteObject(); out.writeInt(5); out.writeObject(new Point(8, 9)); out.writeUTF("left"); }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException { in.defaultReadObject(); }
    }
    static class Greedy implements Serializable {
        private static final long serialVersionUID = 2; transient String got;
        private void writeObject(ObjectOutputStream out) throws IOException { out.writeInt(5); out.writeObject("mid"); }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            StringBuilder b = new StringBuilder();
            try { in.readObject(); } catch (OptionalDataException e) { b.append(e.length).append(e.eof); }
            b.append(in.readInt()).append(in.readObject()).append(in.read());
            try { in.readObject(); } catch (OptionalDataException e) { b.append(e.length).append(e.eof); }
            got = b.toString();
        }
    }
    static class Chain implements Serializable { private static final long serialVersionUID = 3; int n; Chain(int n) { this.n = n; } Object writeReplace() { return n > 0 ? new Chain(n - 1) : this; } }

    static byte[] bytes(Object o) throws IOException { ByteArrayOutputStream b = new ByteArrayOutputStream(); try (ObjectOutputStream s = new ObjectOutputStream(b)) { s.writeObject(o); } return b.toByteArray(); }
    static Object back(byte[] b) throws IOException, ClassNotFoundException { try (ObjectInputStream s = new ObjectInputStream(new ByteArrayInputStream(b))) { return s.readObject(); } }
    static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte v : b) s.append(Character.forDigit(v >> 4 & 15, 16)).append(Character.forDigit(v & 15, 16)); return s.toString(); }
    static void show(String name, Object o) {
        try { byte[] b = bytes(o); System.out.println(name + " " + hex(b)); byte[] again = bytes(back(b)); System.out.println(name + " again " + Arrays.equals(b, again)); }
        catch (Exception e) { System.out.println(name + " ! " + e); }
    }
    static void id(Class<?> c) { ObjectStreamClass d = ObjectStreamClass.lookup(c); System.out.println(c.getName() + " " + (d == null ? "none" : d.getSerialVersionUID() + " " + Arrays.toString(d.getFields()))); }

    public static void main(String[] args) throws Exception {
        for (Class<?> c : new Class<?>[] {Point.class, Square.class, Asserts.class, Generic.class, IntGeneric.class, Inner.class, Color.class, NoMaker.class, int[].class, long[][].class, String[].class, Object[].class, Point[].class, Color[].class, ArrayList.class, HashMap.class, BigDecimal.class, Integer.class, Number.class}) id(c);
        show("point", new Point(3, -4)); show("square", new Square()); show("asserts", new Asserts()); show("generic", new IntGeneric(12)); show("orphan", new Orphan());
        show("red", Color.RED); show("green", Color.GREEN); show("colors", new Color[] {Color.GREEN, Color.RED, Color.GREEN});
        show("unread", new Object[] {new Unread(), "after"}); show("greedy", new Greedy()); System.out.println(((Greedy) back(bytes(new Greedy()))).got);
        show("chain", new Chain(3)); show("inner", new Object[] {"x", 1, 2L, 3.5, 2f, 'c', true, (byte) 4, (short) 5});
        int near = args.length + 6; show("local", new Serializable() { int own = near; });
        show("list", new ArrayList<>(List.of("a", "b"))); show("immutable", List.of(1, 2, 3)); show("one", Collections.singletonList("z")); show("array", Arrays.asList(1, 2)); show("linked", new LinkedList<>(List.of("q")));
        Map<String, Integer> m = new HashMap<>(); m.put("k", 1); m.put("j", 2); show("hash", m); show("tree", new TreeMap<>(m)); show("linkedmap", new LinkedHashMap<>(m)); show("set", new HashSet<>(m.keySet())); show("treeset", new TreeSet<>(m.keySet()));
        show("big", new BigInteger("-123456789012345678901234567890")); show("decimal", new BigDecimal("-12.3400")); show("date", new Date(86400000L)); show("uuid", new UUID(1, 2)); show("bits", BitSet.valueOf(new long[] {5}));
        show("floats", new double[] {Double.NaN, -0.0, 1.5}); show("enummap", new EnumMap<>(Map.of(Color.GREEN, "g"))); show("deque", new ArrayDeque<>(List.of(1, 2))); show("optional", Optional.of(1));
        show("class", new Object[] {Point.class, int.class, String[].class, Color.class}); show("shape", (Shape & Serializable) new Square()); show("locale", Locale.FRANCE); show("random", new Random(5));
        byte[] cut = bytes(new Point(1, 1)); try { back(Arrays.copyOf(cut, cut.length - 3)); } catch (Exception e) { System.out.println(e); } try { back(new byte[] {1, 2, 3, 4}); } catch (Exception e) { System.out.println(e); }
    }
}
