import java.io.*;
import java.math.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;

/** Library classes, records and subclasses of the stream classes, written and read back. */
public class StreamLibrary {
    record Pair(int a, String b) implements Serializable { }
    record Strict(int a, List<Pair> more) implements Serializable { static int made; Strict { if (a < 0) throw new IllegalArgumentException("low " + a); made++; } Strict(int a) { this(a, null); } private void writeObject(ObjectOutputStream o) { throw new IllegalStateException(); } }
    static class Ordered implements Comparator<String>, Serializable { public int compare(String a, String b) { return b.compareTo(a); } }
    static class Base implements Serializable { protected Object readResolve() { return "resolved " + getClass().getSimpleName(); } int k = 1; }
    static class Derived extends Base { int z = 2; }
    static class Filtered extends ObjectOutputStream { Filtered(OutputStream o) throws IOException { super(o); enableReplaceObject(true); } @Override protected Object replaceObject(Object o) { return o instanceof Integer i ? (Object) ("i" + i) : o; } }
    static class Picky extends ObjectInputStream { Picky(InputStream i) throws IOException { super(i); enableResolveObject(true); } @Override protected Class<?> resolveClass(ObjectStreamClass d) throws IOException, ClassNotFoundException { System.out.println("resolve " + d.getName()); return super.resolveClass(d); } @Override protected Object resolveObject(Object o) { return o instanceof String s ? s + "?" : o; } }
    static class Checked implements Serializable, ObjectInputValidation { int v = 3; private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException { in.registerValidation(this, 1); in.defaultReadObject(); } public void validateObject() throws InvalidObjectException { if (v == 3) throw new InvalidObjectException("three"); } }

    static byte[] bytes(Object o) throws IOException { ByteArrayOutputStream b = new ByteArrayOutputStream(); try (ObjectOutputStream s = new ObjectOutputStream(b)) { s.writeObject(o); } return b.toByteArray(); }
    static Object back(byte[] b) throws IOException, ClassNotFoundException { try (ObjectInputStream s = new ObjectInputStream(new ByteArrayInputStream(b))) { return s.readObject(); } }
    static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte v : b) s.append(Character.forDigit(v >> 4 & 15, 16)).append(Character.forDigit(v & 15, 16)); return s.toString(); }
    static void show(String name, Object o) {
        try { byte[] b = bytes(o); System.out.println(name + " " + hex(b)); Object r = back(b); System.out.println(name + " again " + Arrays.equals(b, bytes(r)) + " " + (r instanceof Object[] ? "" : r)); }
        catch (Exception e) { System.out.println(name + " ! " + e); }
    }
    public static void main(String[] args) throws Exception {
        for (int step = 0; step <= 28; step++) switch (step) {
            case 0 -> { show("base", new Derived()); show("cmp", new TreeSet<>(new Ordered())); }
            case 1 -> show("chm", new ConcurrentHashMap<>(Map.of("a", 1)));
            case 2 -> show("cow", new CopyOnWriteArrayList<>(List.of(1, 2)));
            case 3 -> show("pq", new PriorityQueue<>(List.of(3, 1, 2)));
            case 4 -> show("map", Map.of("a", 1));
            case 5 -> show("date", LocalDate.of(2020, 2, 3));
            case 6 -> show("time", LocalDateTime.of(2020, 2, 3, 4, 5, 6));
            case 7 -> show("dur", Duration.ofMillis(1234));
            case 9 -> show("record", new Pair(1, "x"));
            case 12 -> show("unmod", Collections.unmodifiableMap(new TreeMap<>(Map.of("a", 1))));
            case 13 -> show("sync", Collections.synchronizedList(new ArrayList<>(List.of(1))));
            case 14 -> show("empty", new Object[] {Collections.emptyList(), Collections.emptyMap(), Optional.class, Comparator.naturalOrder(), Collections.reverseOrder()});
            case 15 -> { ByteArrayOutputStream b = new ByteArrayOutputStream(); try (Filtered f = new Filtered(b)) { f.writeObject(new ArrayList<>(List.of(1, "s"))); } try (Picky p = new Picky(new ByteArrayInputStream(b.toByteArray()))) { System.out.println(p.readObject()); } }
            case 16 -> show("checked", new Checked());
            case 17 -> show("enumset", EnumSet.of(TimeUnit.DAYS, TimeUnit.HOURS));
            case 18 -> show("context", new Object[] {new MathContext(5), RoundingMode.UP, new SimpleTimeZone(3600000, "X")});
            case 20 -> show("file", new File("a"));
            case 21 -> show("identity", new IdentityHashMap<>(Map.of("a", 1)));
            case 22 -> show("cal", new GregorianCalendar(TimeZone.getTimeZone("UTC")).getTimeZone());
            case 23 -> show("sublist", new ArrayList<>(List.of(1, 2, 3)).subList(0, 2));
            case 24 -> show("vector", new Vector<>(List.of(1)));
            case 26 -> show("strict", new Strict(5, null)); case 27 -> { byte[] b = bytes(new Strict(5, null)); for (int i = 0; i + 3 < b.length; i++) if (b[i] == 0 && b[i + 1] == 0 && b[i + 2] == 0 && b[i + 3] == 5) b[i] = -1; try { back(b); } catch (Exception e) { System.out.println(e + " " + e.getCause()); } }
            case 28 -> { for (Object o : new Object[] {new Object(), Optional.of(1), new Thread(() -> { }), new ByteArrayOutputStream()}) show("no", o); }
            case 25 -> show("props", new Object[] {new Properties(), new Hashtable<>(Map.of("a", 1)), new Stack<Integer>()});
        }
    }
}
