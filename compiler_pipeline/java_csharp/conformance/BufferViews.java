import java.nio.*;
import java.util.*;

/** Typed views of byte buffers, both byte orders, and the bits of NaN. */
public class BufferViews {
    static String hex(ByteBuffer b) { StringBuilder s = new StringBuilder(); for (int i = 0; i < b.capacity(); i++) s.append(String.format("%02x", b.get(i))); return s.toString(); }
    interface Run { Object run() throws Exception; }
    static void t(String n, Run r) { String s; try { s = String.valueOf(r.run()); } catch (Exception e) { s = e.toString(); } System.out.println(n + " " + s); }
    static ByteBuffer fresh(ByteOrder o) { ByteBuffer b = ByteBuffer.allocate(43).order(o); for (int i = 0; i < 43; i++) b.put(i, (byte) (i * 37 + 5)); b.position(3); return b; }
    static void all(ByteOrder o) {
        ByteBuffer b = fresh(o);
        IntBuffer i = b.asIntBuffer(); t("int", () -> i + " " + i.get() + " " + i.get(5) + " " + i.order() + " " + i.isDirect() + " " + i.hasArray() + " " + i.isReadOnly() + " " + b.position());
        t("intput", () -> { i.put(0x01020304).put(7, -2); i.put(new int[] {9, 8, 7}, 1, 2); return hex(b) + i; });
        t("intslice", () -> { IntBuffer s = i.slice(); s.put(0, 77); return s + " " + i.get(i.position()) + " " + i.slice(2, 3).get(1) + " " + i.duplicate() + " " + i.compact() + hex(b); });
        t("introom", () -> { i.clear(); i.position(i.limit()); return i.get(); }); t("introom2", () -> i.put(1)); t("intindex", () -> i.get(10)); t("intarray", () -> i.array());
        LongBuffer l = b.asLongBuffer(); t("long", () -> l + " " + l.get(2) + " " + l.put(1, Long.MIN_VALUE + 5).get(1) + " " + l.equals(b.duplicate().order(o).asLongBuffer()) + " " + l.hashCode() + " " + l.compareTo(fresh(o).asLongBuffer()) + hex(b));
        ShortBuffer s = b.asShortBuffer(); t("short", () -> { short[] x = new short[5]; s.get(x); return Arrays.toString(x) + s + s.mismatch(fresh(o).asShortBuffer()) + s.put(0, (short) -9).get(0); });
        CharBuffer c = b.asCharBuffer(); t("char", () -> { c.put("Hi\u20ac"); c.flip(); return c + "|" + c.length() + "|" + c.charAt(1) + "|" + c.subSequence(1, 3) + "|" + c.toString().length() + hex(b); });
        FloatBuffer f = b.asFloatBuffer(); t("float", () -> f.put(1.5f).put(Float.NaN).put(0, -0.0f).get(0) + " " + f + f.get(1) + " " + f.get(4) + hex(b));
        DoubleBuffer d = b.asDoubleBuffer(); t("double", () -> d.put(Math.PI).put(3, 1e-300).get(0) + " " + d.get(3) + " " + d + hex(b));
        ByteBuffer r = b.asReadOnlyBuffer().order(o); t("ro", () -> r.asIntBuffer().isReadOnly() + " " + r.asIntBuffer() + r.asLongBuffer().get(0)); t("roput", () -> r.asIntBuffer().put(1)); t("ro2", () -> i.asReadOnlyBuffer().put(0, 1)); t("rochar", () -> r.asCharBuffer().get(2) + "" + r.asCharBuffer().slice());
        ByteBuffer v = ByteBuffer.allocateDirect(24).order(o); t("direct", () -> { v.position(4); IntBuffer x = v.asIntBuffer(); x.put(3).put(4); return x + " " + x.isDirect() + " " + v.getInt(4) + hex(v); });
        t("bulk", () -> { IntBuffer x = IntBuffer.wrap(new int[] {1, 2, 3}); i.clear(); i.put(x); return i + " " + x + " " + i.get(2) + " " + IntBuffer.allocate(20).put((IntBuffer) i.clear()).get(1); });
        t("order", () -> { b.order(o == ByteOrder.BIG_ENDIAN ? ByteOrder.LITTLE_ENDIAN : ByteOrder.BIG_ENDIAN); return i.get(0) + " " + b.asIntBuffer().get(0) + " " + b.slice().order() + " " + b.slice().asShortBuffer().get(0); });
    }
    public static void main(String[] args) { all(ByteOrder.BIG_ENDIAN); all(ByteOrder.LITTLE_ENDIAN); t("empty", () -> ByteBuffer.allocate(3).asIntBuffer()); t("tiny", () -> ByteBuffer.allocate(3).asIntBuffer().get()); }
}
