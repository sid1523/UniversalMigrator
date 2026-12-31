import java.lang.reflect.*;
import java.util.*;
import java.util.function.*;
public class Generics {
    interface Pairing<A, B extends Comparable<B>> { A first(); B second(); }
    static class Base<T> { public T value; public List<? extends T> many; public T[] row; public Map<String, List<T[]>>[] deep; public int plain; public List raw; public T get() { return value; } }
    static class Inner<K extends Number & Comparable<K>> extends Base<K> implements Pairing<List<K>, String>, Function<Map<? super K, ?>, int[]> {
        public class Node<V> { public Map<K, V> both; public Node<K> next; public class Leaf { public V v; public Node<V>.Leaf same; } }
        public List<K> first() { return null; } public String second() { return ""; } public int[] apply(Map<? super K, ?> m) { return null; }
        public <X extends Throwable, Y> Map<X, ? extends Y[]> mix(X x, Y[] ys, int n, List<int[]> in) throws X { return null; } public static <Q> Q same(Q q) { return q; } public void none(String s) { }
    }
    static class Whole extends Inner<Integer> { }
    static class Plain { public String s; }
    enum Kind { A, B }
    static String kind(Type t) {
        if (t == null) return "null";
        String s = t.getTypeName();
        if (t instanceof ParameterizedType p) return "P[" + s + " raw " + p.getRawType() + " owner " + p.getOwnerType() + " args " + kinds(p.getActualTypeArguments()) + "]";
        if (t instanceof TypeVariable<?> v) return "V[" + v.getName() + " of " + v.getGenericDeclaration() + "]";
        if (t instanceof WildcardType w) return "W[" + s + " up " + kinds(w.getUpperBounds()) + " low " + kinds(w.getLowerBounds()) + "]";
        if (t instanceof GenericArrayType g) return "G[" + kind(g.getGenericComponentType()) + "]";
        return "C[" + s + "]";
    }
    static String kinds(Type[] ts) { StringJoiner j = new StringJoiner(", ", "{", "}"); for (Type t : ts) j.add(kind(t)); return j.toString(); }
    /** Java gives the methods in no fixed order, and the comparison records only the first calls of each method. */
    static Method[] sorted(Method[] ms) { Arrays.sort(ms, Comparator.comparing(Method::toString)); return ms; }
    static void show(Class<?> c) {
        StringBuilder b = new StringBuilder(c.getName()); for (TypeVariable<?> v : c.getTypeParameters()) b.append(" <").append(v).append(" ").append(kinds(v.getBounds())).append(">");
        System.out.println(b + " super " + kind(c.getGenericSuperclass()) + " all " + kinds(c.getGenericInterfaces()));
    }
    public static void main(String[] args) throws Exception {
        for (Class<?> c : new Class<?>[] {Base.class, Inner.class, Inner.Node.class, Inner.Node.Leaf.class, Whole.class, Plain.class, Kind.class, Pairing.class, String.class, int.class, int[].class, String[].class, Object.class, List.class, Map.class, ArrayList.class, HashMap.class, Comparable.class, Function.class}) show(c);
        for (Class<?> c : new Class<?>[] {Base.class, Inner.Node.class, Inner.Node.Leaf.class, Plain.class}) for (Field f : c.getFields()) if (!f.isSynthetic()) System.out.println(f.getName() + " " + kind(f.getGenericType()));
        List<String> out = new ArrayList<>();
        for (Class<?> c : new Class<?>[] {Base.class, Inner.class}) for (Method m : sorted(c.getDeclaredMethods())) { StringBuilder b = new StringBuilder(m.getName() + (m.isBridge() ? " bridge " : " ")); for (TypeVariable<Method> v : m.getTypeParameters()) b.append(v).append(kinds(v.getBounds())).append(' '); out.add(b + kind(m.getGenericReturnType()) + " " + kinds(m.getGenericParameterTypes())); }
        Collections.sort(out); for (String s : out) System.out.println(s);
        Type a = Base.class.getField("deep").getGenericType(), b = Base.class.getField("deep").getGenericType(); System.out.println(a.equals(b) + " " + (a.hashCode() == b.hashCode()) + " " + Inner.class.getGenericSuperclass().equals(Inner.class.getGenericSuperclass()) + " " + Base.class.getTypeParameters()[0].equals(Base.class.getField("value").getGenericType()) + " " + Whole.class.getGenericSuperclass().equals(Inner.class.getGenericSuperclass()));
        Supplier<List<String>> local = new Supplier<>() { public List<String> get() { return null; } }; System.out.println(kinds(local.getClass().getGenericInterfaces()) + " " + new ArrayList<Map<String, Integer>>() { }.getClass().getGenericSuperclass());
    }
}
