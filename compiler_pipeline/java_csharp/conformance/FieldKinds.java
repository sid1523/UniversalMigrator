import java.io.*;
import java.lang.reflect.*;
import java.util.*;

/** Fields of every primitive type by reflection, classes of primitive types in a stream, and names without a class. */
public class FieldKinds {
    public static class All { public boolean z = true; public byte b = -3; public short s = 300; public char c = 'x'; public long l = 1L << 40; public float f = 1.5f; public double d = 0.1; public static final double PI = 3.0; public static final boolean ON = true; public static final char STAR = '*'; public static final float HALF = .5f; public static final long BIG = 7; public static final byte ONE = 1; public static final short TWO = 2; }
    interface Bare { }
    static void show(ThrowingRun r) { try { r.run(); } catch (Exception e) { System.out.println(e); } }
    interface ThrowingRun { void run() throws Exception; }
    public static void main(String[] args) throws Exception {
        All a = new All(); Class<?> k = All.class;
        System.out.println(k.getField("z").getBoolean(a) + " " + k.getField("b").getByte(a) + " " + k.getField("s").getShort(a) + " " + k.getField("c").getChar(a) + " " + k.getField("l").getLong(a) + " " + k.getField("f").getFloat(a) + " " + k.getField("d").getDouble(a) + " " + k.getField("ON").getBoolean(null));
        k.getField("z").setBoolean(a, false); k.getField("b").setByte(a, (byte) 9); k.getField("s").setShort(a, (short) 8); k.getField("c").setChar(a, 'q'); k.getField("l").setLong(a, 7L); k.getField("f").setFloat(a, 6f); k.getField("d").setDouble(a, 5e-9);
        System.out.println(a.z + " " + a.b + " " + a.s + " " + a.c + " " + a.l + " " + a.f + " " + a.d);
        show(() -> k.getField("PI").setDouble(null, 1e10)); show(() -> k.getField("ON").setBoolean(null, false)); show(() -> k.getField("STAR").setChar(null, 'c')); show(() -> k.getField("HALF").setFloat(null, 2f)); show(() -> k.getField("BIG").setLong(null, 2L)); show(() -> k.getField("ONE").setByte(null, (byte) 4)); show(() -> k.getField("TWO").setShort(null, (short) 4));
        ByteArrayOutputStream o = new ByteArrayOutputStream(); ObjectOutputStream w = new ObjectOutputStream(o); for (Class<?> c : new Class<?>[] {void.class, int.class, boolean.class}) w.writeObject(c); w.close(); StringBuilder hex = new StringBuilder(); for (byte x : o.toByteArray()) hex.append(String.format("%02x", x)); System.out.println(hex);
        ObjectInputStream in = new ObjectInputStream(new ByteArrayInputStream(o.toByteArray())); System.out.println(in.readObject() + " " + in.readObject() + " " + (in.readObject() == boolean.class));
        for (String n : new String[] {"java.lang.xxx", "java.util.map", "java.lang."}) show(() -> Class.forName(n));
        System.out.println(StringBuilder.class.newInstance().append("made").length() + " " + Arrays.toString(Proxy.class.getInterfaces()));
    }
}
