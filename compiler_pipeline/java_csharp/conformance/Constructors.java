import java.lang.reflect.Constructor;
import java.util.*;

/** Lower case of a Greek sigma next to punctuation, and constructors as text and as keys. */
public class Constructors {
    static class Made { public Made(int i, String[] a, List<String> l) throws java.io.IOException, IllegalStateException { } protected Made(long[][] x) { } private Made() { } Made(Map.Entry<String, ?>... e) throws Exception { } }
    class Inner { Inner(char c) { } }
    public static void main(String[] a) throws Exception {
        int h = 0; for (char c : "!#$%&()*+,/:;<=>?@[\\]^`{|}~ \t".toCharArray()) for (String s : new String[] {"\u0391\u03a3" + c + "x", c + "\u03a3\u0391", c + "\u03a3" + c, "A\u03a3" + c + "\u03a3", "\u039f\u0394\u039f\u03a3" + c + "\u03a31"}) {
            String l; try { l = s.toLowerCase(); } catch (RuntimeException e) { l = "?"; } StringBuilder b = new StringBuilder(); for (char x : l.toCharArray()) b.append(Integer.toHexString(x)).append(' '); System.out.println(b); }
        for (Class<?> c : new Class<?>[] {Made.class, Inner.class}) { String[] all = new String[c.getDeclaredConstructors().length]; int n = 0; for (Constructor<?> k : c.getDeclaredConstructors()) all[n++] = k + " " + k.hashCode() + " " + k.isVarArgs(); Arrays.sort(all); for (String x : all) System.out.println(x); }
        Constructor<?> one = Made.class.getDeclaredConstructor(long[][].class), two = Made.class.getDeclaredConstructor(long[][].class); System.out.println(one.equals(two) + " " + one.equals(Made.class.getDeclaredConstructor()) + " " + new HashSet<Object>(List.of(one)).contains(two));
        System.out.println(Object.class.getConstructor().getModifiers() + " " + Object.class.getDeclaredConstructor());
    }
}
