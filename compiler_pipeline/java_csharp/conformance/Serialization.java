import java.io.*;
import java.util.*;
import java.util.concurrent.Callable;

/** ObjectOutputStream / ObjectInputStream / ObjectStreamClass / ObjectStreamField conformance (JDK 17). */
public class Serialization {
    static void show(String label, Callable<Object> c) {
        try {
            Object o = c.call();
            System.out.println(label + " = " + o);
        } catch (Throwable t) {
            System.out.println(label + " ! " + t.getClass().getName() + (t.getMessage() == null ? "" : ": " + t.getMessage()));
        }
    }

    static byte[] serialize(Object o) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(bos)) {
            oos.writeObject(o);
        }
        return bos.toByteArray();
    }

    static Object deserialize(byte[] bytes) throws Exception {
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(bytes))) {
            return ois.readObject();
        }
    }

    static String hex(byte[] b, int max) {
        StringBuilder sb = new StringBuilder();
        int n = Math.min(b.length, max);
        for (int i = 0; i < n; i++) sb.append(String.format("%02x", b[i] & 0xFF));
        return sb.toString();
    }

    enum Color { RED, GREEN, BLUE }

    static class AllPrimitives implements Serializable {
        private static final long serialVersionUID = 101L;
        boolean z;
        byte b;
        char c;
        short s;
        int i;
        long j;
        float f;
        double d;
        transient int skip = 999;
        static int shared = 77;
        String text;

        AllPrimitives(boolean z, byte b, char c, short s, int i, long j, float f, double d, String text) {
            this.z = z; this.b = b; this.c = c; this.s = s; this.i = i; this.j = j; this.f = f; this.d = d; this.text = text;
        }
        @Override public String toString() {
            return z + "," + b + "," + (int) c + "," + s + "," + i + "," + j + ","
                + Float.floatToRawIntBits(f) + "," + Double.doubleToRawLongBits(d)
                + ",skip=" + skip + ",text=" + text;
        }
    }

    static class NonSerBase {
        int baseVal = 42;
        String baseInit;
        NonSerBase() { baseInit = "ran-base-ctor"; }
    }

    static class SerChild extends NonSerBase implements Serializable {
        private static final long serialVersionUID = 102L;
        int childVal;
        SerChild(int v) { this.baseVal = 999; this.childVal = v; }
        @Override public String toString() { return baseVal + "/" + baseInit + "/" + childVal; }
    }

    static class NonSerNoDefault {
        int x;
        NonSerNoDefault(int x) { this.x = x; }
    }

    static class BadChild extends NonSerNoDefault implements Serializable {
        private static final long serialVersionUID = 103L;
        BadChild(int x) { super(x); }
    }

    static class NotSer { int v = 1; }

    static class Node implements Serializable {
        private static final long serialVersionUID = 104L;
        String name;
        Node next;
        Node(String name) { this.name = name; }
    }

    static class SerSuper implements Serializable {
        private static final long serialVersionUID = 105L;
        int a = 1;
        String tag = "super";
        private void writeObject(ObjectOutputStream out) throws IOException {
            out.defaultWriteObject();
            out.writeInt(a * 10);
        }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            in.defaultReadObject();
            a = in.readInt() + a;
        }
    }

    static class SerSub extends SerSuper {
        private static final long serialVersionUID = 106L;
        int b = 2;
        private void writeObject(ObjectOutputStream out) throws IOException {
            out.defaultWriteObject();
            out.writeUTF("sub-extra:" + b);
        }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            in.defaultReadObject();
            tag = tag + "|" + in.readUTF();
        }
        @Override public String toString() { return a + "," + b + "," + tag; }
    }

    static class Replaced implements Serializable {
        private static final long serialVersionUID = 107L;
        int value;
        Replaced(int value) { this.value = value; }
        Object writeReplace() { return new Resolved(value + 100); }
    }

    static class Resolved implements Serializable {
        private static final long serialVersionUID = 108L;
        final int value;
        Resolved(int value) { this.value = value; }
        Object readResolve() { return value == 107 ? SINGLETON : this; }
        static final Resolved SINGLETON = new Resolved(107);
        @Override public String toString() { return "Resolved(" + value + ")"; }
    }

    static class WithFieldsApi implements Serializable {
        private static final long serialVersionUID = 109L;
        private static final ObjectStreamField[] serialPersistentFields = {
            new ObjectStreamField("count", int.class),
            new ObjectStreamField("label", String.class),
            new ObjectStreamField("flag", boolean.class)
        };
        transient int count;
        transient String label;
        transient boolean flag;
        transient boolean defaultedCount;
        transient String missingCheck;

        WithFieldsApi(int count, String label, boolean flag) {
            this.count = count; this.label = label; this.flag = flag;
        }
        private void writeObject(ObjectOutputStream out) throws IOException {
            ObjectOutputStream.PutField pf = out.putFields();
            pf.put("count", count);
            pf.put("label", label);
            pf.put("flag", flag);
            out.writeFields();
        }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            ObjectInputStream.GetField gf = in.readFields();
            count = gf.get("count", -1);
            label = (String) gf.get("label", "fallback");
            flag = gf.get("flag", false);
            defaultedCount = gf.defaulted("count");
            try { gf.defaulted("nonexistent"); missingCheck = "no-throw"; }
            catch (IllegalArgumentException e) { missingCheck = e.getMessage(); }
        }
        @Override public String toString() { return count + "," + label + "," + flag + ",def=" + defaultedCount + ",missing=" + missingCheck; }
    }

    static class ExtData implements Externalizable {
        private static final long serialVersionUID = 110L;
        int x;
        String y;
        public ExtData() { this.x = -1; this.y = "default"; }
        ExtData(int x, String y) { this.x = x; this.y = y; }
        @Override public void writeExternal(ObjectOutput out) throws IOException {
            out.writeInt(x);
            out.writeUTF(y);
        }
        @Override public void readExternal(ObjectInput in) throws IOException {
            x = in.readInt();
            y = in.readUTF();
        }
        @Override public String toString() { return "Ext(" + x + "," + y + ")"; }
    }

    static class ExtNoPublicCtor implements Externalizable {
        private static final long serialVersionUID = 111L;
        ExtNoPublicCtor() { }
        @Override public void writeExternal(ObjectOutput out) { }
        @Override public void readExternal(ObjectInput in) { }
    }

    static class Validated implements Serializable, ObjectInputValidation {
        private static final long serialVersionUID = 112L;
        static final List<String> events = new ArrayList<>();
        String name;
        int prio;
        Validated child;
        Validated(String name, int prio) { this.name = name; this.prio = prio; }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            in.defaultReadObject();
            in.registerValidation(this, prio);
        }
        @Override public void validateObject() { events.add(name + "@" + prio); }
    }

    static class Pair implements Serializable {
        private static final long serialVersionUID = 113L;
        Object first;
        Object second;
        Pair(Object first, Object second) { this.first = first; this.second = second; }
    }

    static class BaseV1 implements Serializable {
        private static final long serialVersionUID = 114L;
        int keep = 11;
    }

    static class BlockDataHolder implements Serializable {
        private static final long serialVersionUID = 115L;
        int id;
        byte[] blob;
        BlockDataHolder(int id, byte[] blob) { this.id = id; this.blob = blob; }
        private void writeObject(ObjectOutputStream out) throws IOException {
            out.defaultWriteObject();
            byte[] extra = new byte[1200];
            for (int i = 0; i < extra.length; i++) extra[i] = (byte) (i & 0x7F);
            out.write(extra); // crosses 1024-byte TC_BLOCKDATA / TC_BLOCKDATALONG boundary
            out.writeUTF("tail");
        }
        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            in.defaultReadObject();
            byte[] extra = new byte[1200];
            in.readFully(extra);
            int sum = 0;
            for (byte b : extra) sum += b;
            if (sum != 74280) throw new InvalidObjectException("bad sum " + sum);
            String tail = in.readUTF();
            if (!"tail".equals(tail)) throw new InvalidObjectException("bad tail " + tail);
        }
    }

    public static void main(String[] args) throws Exception {
        // 1. Stream header & basic null/primitive/string encoding
        byte[] nullBytes = serialize(null);
        show("nullHeader", () -> hex(nullBytes, 16) + " len=" + nullBytes.length);
        show("nullRead", () -> deserialize(nullBytes));
        show("badHeader", () -> deserialize(new byte[] { 0x00, 0x01, 0x00, 0x05 }));

        // 2. Modified UTF-8: ASCII, NUL, 2-byte (U+00E9), 3-byte (U+20AC), supplementary pair (U+1F600)
        String tricky = "a\u0000\u00e9\u20ac\uD83D\uDE00z";
        String rtTricky = (String) deserialize(serialize(tricky));
        show("modUtf8", () -> tricky.equals(rtTricky) + " len=" + rtTricky.length() + " cp=" + rtTricky.codePointCount(0, rtTricky.length()));

        // 3. Long string (> 65535 bytes -> TC_LONGSTRING)
        String longStr = "x".repeat(70000);
        byte[] longBytes = serialize(longStr);
        show("longStringTag", () -> String.format("0x%02x len=%d same=%s", longBytes[4] & 0xFF, longBytes.length, longStr.equals(deserialize(longBytes))));

        // 4. All primitive fields, -0.0, NaN, transient skipped, static untouched
        AllPrimitives ap = new AllPrimitives(true, (byte) -128, '\u2603', (short) -32000, Integer.MIN_VALUE, Long.MAX_VALUE, -0.0f, Double.NaN, "hi");
        ap.skip = 123;
        byte[] apBytes = serialize(ap);
        AllPrimitives.shared = 555;
        AllPrimitives ap2 = (AllPrimitives) deserialize(apBytes);
        show("allPrims", () -> ap2 + " shared=" + AllPrimitives.shared);

        // 5. Field descriptor ordering in ObjectStreamClass
        ObjectStreamClass osc = ObjectStreamClass.lookup(AllPrimitives.class);
        List<String> fdesc = new ArrayList<>();
        for (ObjectStreamField f : osc.getFields()) fdesc.add(f.getTypeCode() + ":" + f.getName() + ":" + (f.getTypeString() == null ? "null" : f.getTypeString()) + ":" + f.getOffset());
        show("oscFields", () -> osc.getSerialVersionUID() + " " + fdesc);
        show("stringSuid", () -> ObjectStreamClass.lookup(String.class).getSerialVersionUID());
        show("enumSuid", () -> ObjectStreamClass.lookup(Color.class).getSerialVersionUID());
        show("arraySuid", () -> ObjectStreamClass.lookup(int[].class).getSerialVersionUID() + "," + ObjectStreamClass.lookup(String[].class).getSerialVersionUID());
        byte[] intArrBytes = serialize(new int[] { 1 });
        show("arrayWireSuid", () -> hex(Arrays.copyOfRange(intArrBytes, 10, 18), 8));
        show("notSerLookup", () -> ObjectStreamClass.lookup(NotSer.class) + " / any=" + (ObjectStreamClass.lookupAny(NotSer.class) != null));
        show("proxySuid", () -> ObjectStreamClass.lookup(java.lang.reflect.Proxy.class).getSerialVersionUID());

        // 6. Non-serializable superclass constructor runs; missing no-arg throws InvalidClassException
        SerChild sc = (SerChild) deserialize(serialize(new SerChild(7)));
        show("nonSerSuper", () -> sc);
        show("badSuper", () -> deserialize(serialize(new BadChild(5))));
        show("notSerializable", () -> serialize(new NotSer()));

        // 7. Identity sharing & cycles (including distinct Strings!)
        Node n1 = new Node("n1"), n2 = new Node("n2");
        n1.next = n2; n2.next = n1;
        Node r1 = (Node) deserialize(serialize(n1));
        show("cycle", () -> r1.name + "->" + r1.next.name + "->" + (r1.next.next == r1));

        String sA = new String("dup");
        String sB = new String("dup");
        Pair pDiff = (Pair) deserialize(serialize(new Pair(sA, sB)));
        Pair pSame = (Pair) deserialize(serialize(new Pair(sA, sA)));
        show("stringIdentity", () -> "diff=" + (pDiff.first == pDiff.second) + " same=" + (pSame.first == pSame.second));

        // 8. Primitive and object arrays, multidimensional arrays
        Object[] arrPack = {
            new boolean[] { true, false },
            new byte[] { -1, 0, 127 },
            new char[] { 'A', '\u03A9' },
            new short[] { -2, 300 },
            new int[] { 10, -20, 30 },
            new long[] { 1L << 40, -1L },
            new float[] { 1.5f, Float.POSITIVE_INFINITY },
            new double[] { -0.0, Double.NEGATIVE_INFINITY },
            new String[][] { { "a", null }, { "b", "c" } }
        };
        Object[] arrOut = (Object[]) deserialize(serialize(arrPack));
        show("arrays", () -> Arrays.toString((boolean[]) arrOut[0]) + " " + Arrays.toString((byte[]) arrOut[1])
            + " " + Arrays.toString((int[]) arrOut[4]) + " " + Arrays.deepToString((String[][]) arrOut[8]));

        // 9. Enums and Class objects
        Object[] ec = (Object[]) deserialize(serialize(new Object[] { Color.GREEN, Color.GREEN, String.class, int[].class, Color.class }));
        show("enumClass", () -> ec[0] + " same=" + (ec[0] == ec[1]) + " " + ((Class<?>) ec[2]).getName() + " " + ((Class<?>) ec[3]).getName() + " " + ((Class<?>) ec[4]).getName());

        // 10. Custom writeObject / readObject in hierarchy (top-down order)
        SerSub sub = (SerSub) deserialize(serialize(new SerSub()));
        show("hierarchyHooks", () -> sub);

        // 11. writeReplace / readResolve (including singleton identity)
        Object rep1 = deserialize(serialize(new Replaced(7)));
        Object rep2 = deserialize(serialize(new Replaced(9)));
        show("replaceResolve", () -> rep1 + " singleton=" + (rep1 == Resolved.SINGLETON) + " other=" + rep2);

        // 12. PutField / GetField + serialPersistentFields
        WithFieldsApi wf = (WithFieldsApi) deserialize(serialize(new WithFieldsApi(13, "lbl", true)));
        show("putGetFields", () -> wf);

        // 13. Externalizable (PROTOCOL_VERSION_2 and PROTOCOL_VERSION_1)
        ExtData ext2 = (ExtData) deserialize(serialize(new ExtData(5, "v2")));
        ByteArrayOutputStream v1os = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(v1os)) {
            oos.useProtocolVersion(ObjectStreamConstants.PROTOCOL_VERSION_1);
            oos.writeObject(new ExtData(6, "v1"));
        }
        ExtData ext1 = (ExtData) deserialize(v1os.toByteArray());
        show("externalizable", () -> ext2 + " " + ext1);
        show("extNoPublicCtor", () -> deserialize(serialize(new ExtNoPublicCtor())));

        // 14. ObjectInputValidation ordering (priority descending, LIFO for ties)
        Validated.events.clear();
        Validated vRoot = new Validated("root", 5);
        Validated vA = new Validated("a", 10);
        Validated vB = new Validated("b", 10);
        Validated vLow = new Validated("low", 1);
        vRoot.child = vA; vA.child = vB; vB.child = vLow;
        deserialize(serialize(vRoot));
        show("validationOrder", () -> Validated.events);

        // 15. reset() clears handle table
        ByteArrayOutputStream resetBos = new ByteArrayOutputStream();
        Node shared = new Node("x");
        try (ObjectOutputStream oos = new ObjectOutputStream(resetBos)) {
            oos.writeObject(shared);
            oos.writeObject(shared);
            oos.reset();
            oos.writeObject(shared);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(resetBos.toByteArray()))) {
            Object o1 = ois.readObject(), o2 = ois.readObject(), o3 = ois.readObject();
            show("reset", () -> "same12=" + (o1 == o2) + " same13=" + (o1 == o3));
        }

        // 16. writeUnshared / readUnshared
        ByteArrayOutputStream usBos = new ByteArrayOutputStream();
        Node u = new Node("u");
        try (ObjectOutputStream oos = new ObjectOutputStream(usBos)) {
            oos.writeUnshared(u);
            oos.writeObject(u);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(usBos.toByteArray()))) {
            Object u1 = ois.readObject(), u2 = ois.readObject();
            show("writeUnshared", () -> "same=" + (u1 == u2));
        }
        ByteArrayOutputStream usReadBos = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(usReadBos)) {
            oos.writeObject(u);
            oos.writeObject(u);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(usReadBos.toByteArray()))) {
            ois.readObject();
            show("readUnsharedBackRef", ois::readUnshared);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(usReadBos.toByteArray()))) {
            ois.readUnshared();
            show("backRefToUnshared", ois::readObject);
        }

        // 17. Block data crossing 1024-byte boundary (TC_BLOCKDATA + TC_BLOCKDATALONG)
        BlockDataHolder bdh = (BlockDataHolder) deserialize(serialize(new BlockDataHolder(9, new byte[] { 1, 2, 3 })));
        show("blockDataLarge", () -> bdh.id + " blobLen=" + bdh.blob.length);

        // 18. serialVersionUID mismatch detected by patching descriptor bytes
        byte[] baseBytes = serialize(new BaseV1());
        byte[] patched = baseBytes.clone();
        patched[patched.length - 1] = 99; // tamper with field value? Better: patch SUID in header
        // Find 8-byte SUID 114L (00 00 00 00 00 00 00 72) and flip LSB
        for (int i = 4; i + 8 <= patched.length; i++) {
            if (patched[i] == 0 && patched[i + 1] == 0 && patched[i + 2] == 0 && patched[i + 3] == 0
                && patched[i + 4] == 0 && patched[i + 5] == 0 && patched[i + 6] == 0 && patched[i + 7] == 114) {
                patched[i + 7] = 115;
                break;
            }
        }
        show("suidMismatch", () -> deserialize(patched));

        // 19. Active stream error conditions
        show("defaultWriteInactive", () -> {
            ByteArrayOutputStream b = new ByteArrayOutputStream();
            try (ObjectOutputStream oos = new ObjectOutputStream(b)) { oos.defaultWriteObject(); }
            return "bad";
        });
        show("defaultReadInactive", () -> {
            try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(serialize(null)))) { ois.defaultReadObject(); }
            return "bad";
        });

        // 20. ObjectStreamField ordering & comparison
        ObjectStreamField fInt = new ObjectStreamField("z", int.class);
        ObjectStreamField fBool = new ObjectStreamField("a", boolean.class);
        ObjectStreamField fStr = new ObjectStreamField("a", String.class);
        ObjectStreamField[] fs = { fStr, fInt, fBool };
        Arrays.sort(fs);
        show("fieldSort", () -> Arrays.toString(fs));
    }
}
