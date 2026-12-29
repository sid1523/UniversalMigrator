import java.util.*;
public class Small {
    enum D { MON, TUE { @Override String s() { return "t"; } }, WED, SUN; String s() { return "x"; } }
    static byte half(byte b) { return (byte) (b / 2); }
    public static void main(String[] args) {
        Byte b = 5; Short s = -3; Object o = b, p = s; Integer i = 5;
        System.out.println(o.equals(i) + " " + o.equals((byte) 5) + " " + (o instanceof Integer) + " " + (o instanceof Byte q ? q + 1 : 0) + " " + o.getClass().getName() + " " + p.getClass().getSimpleName() + " " + String.format("%x %x %d %X", s, (byte) -2, b, -1L));
        List<Byte> l = new ArrayList<>(); for (byte x : new byte[]{3, -1, 2}) l.add(x); Collections.sort(l); System.out.println(l + " " + l.contains((byte) 2) + " " + l.indexOf((byte) -1) + " " + l.hashCode()); byte sum = 0; for (byte x : l) sum += x; System.out.println(sum + " " + half(l.get(0)));
        Map<Short, String> m = new HashMap<>(); m.put((short) 1, "a"); System.out.println(m.get((short) 1) + m.get(1) + " " + Byte.parseByte("-12") + Byte.valueOf((byte) 7) + " " + Byte.toUnsignedInt((byte) -1) + " " + Short.MAX_VALUE + " " + Byte.compare((byte) 1, (byte) 3) + " " + b.compareTo((byte) 9) + " " + b.intValue() + " " + b.hashCode());
        EnumSet<D> e = EnumSet.of(D.WED, D.TUE); System.out.println(e + " " + EnumSet.complementOf(e) + EnumSet.noneOf(D.class) + EnumSet.allOf(D.class) + EnumSet.range(D.TUE, D.SUN) + e.contains(D.MON)); e.add(D.MON); e.remove(D.WED); for (D d : e) System.out.print(d + d.s()); System.out.println(D.TUE.getDeclaringClass().getSimpleName()); EnumMap<D, Integer> em = new EnumMap<>(D.class); em.put(D.SUN, 1); em.put(D.MON, 2); System.out.println(em);
        BitSet a = new BitSet(100); a.set(1); a.set(5, 9); a.flip(6); BitSet c = (BitSet) a.clone(); c.clear(1); a.and(c); System.out.println(a + " " + a.nextSetBit(6) + " " + a.nextClearBit(5) + " " + a.length() + " " + a.hashCode() + " " + a.equals(c) + " " + a.get(5)); for (int k = a.nextSetBit(0); k >= 0; k = a.nextSetBit(k + 1)) System.out.print(k + " "); System.out.println();
    }
}
