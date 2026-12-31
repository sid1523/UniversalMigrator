import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Object serialization conformance: Serializable, transient, serialVersionUID,
 * custom readObject/writeObject, writeReplace/readResolve, Externalizable,
 * non-Serializable superclass, reset/unshared, shared and cyclic references. */
public class ObjectStreams {
    static final class Plain implements Serializable {
        private static final long serialVersionUID = 1001L;
        int i;
        long l;
        double d;
        boolean b;
        String s;
        int[] arr;
        transient int temp;
        transient String cached;
        static int sharedStatic = 42;

        Plain(int i, long l, double d, boolean b, String s, int[] arr, int temp, String cached) {
            this.i = i;
            this.l = l;
            this.d = d;
            this.b = b;
            this.s = s;
            this.arr = arr;
            this.temp = temp;
            this.cached = cached;
        }
    }

    static final class Custom implements Serializable {
        private static final long serialVersionUID = 2002L;
        final String label;
        final int value;
        transient String derived;

        Custom(String label, int value) {
            this.label = label;
            this.value = value;
            this.derived = label + ":" + value;
        }

        private void writeObject(ObjectOutputStream out) throws IOException {
            out.defaultWriteObject();
            out.writeInt(value * 10);
        }

        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            in.defaultReadObject();
            int check = in.readInt();
            if (check != value * 10) {
                throw new InvalidObjectException("checksum mismatch: " + check);
            }
            if (value < 0) {
                throw new InvalidObjectException("negative value: " + value);
            }
            this.derived = "restored:" + label + ":" + check;
        }
    }

    static final class BadVersion implements Serializable {
        private static final long serialVersionUID = 3003L;
        int x;
        BadVersion(int x) { this.x = x; }
    }

    static final class AutoVersion implements Serializable {
        int x;
        AutoVersion(int x) { this.x = x; }
    }

    static final class WithGetPut implements Serializable {
        private static final long serialVersionUID = 4004L;
        private static final ObjectStreamField[] serialPersistentFields = {
            new ObjectStreamField("name", String.class),
            new ObjectStreamField("score", int.class)
        };
        String name;
        int score;

        WithGetPut(String name, int score) {
            this.name = name;
            this.score = score;
        }

        private void writeObject(ObjectOutputStream out) throws IOException {
            ObjectOutputStream.PutField fields = out.putFields();
            fields.put("name", name + "!");
            fields.put("score", score + 1);
            out.writeFields();
        }

        private void readObject(ObjectInputStream in) throws IOException, ClassNotFoundException {
            ObjectInputStream.GetField fields = in.readFields();
            this.name = (String) fields.get("name", "fallback");
            this.score = fields.get("score", -1);
        }
    }

    static final class Singleton implements Serializable {
        private static final long serialVersionUID = 5005L;
        static final Singleton INSTANCE = new Singleton("only");
        final String id;

        private Singleton(String id) { this.id = id; }

        private Object readResolve() {
            return INSTANCE;
        }
    }

    static final class Alias implements Serializable {
        private static final long serialVersionUID = 6006L;
        final int n;
        Alias(int n) { this.n = n; }

        private Object writeReplace() {
            return new Replacement(n * 2);
        }
    }

    static final class Replacement implements Serializable {
        private static final long serialVersionUID = 6007L;
        final int doubled;
        Replacement(int doubled) { this.doubled = doubled; }
    }

    public static final class ExtItem implements Externalizable {
        private static final long serialVersionUID = 7007L;
        int a;
        String b;

        public ExtItem() {
            this.a = -1;
            this.b = "default";
        }

        ExtItem(int a, String b) {
            this.a = a;
            this.b = b;
        }

        @Override
        public void writeExternal(ObjectOutput out) throws IOException {
            out.writeInt(a + 100);
            out.writeUTF(b);
        }

        @Override
        public void readExternal(ObjectInput in) throws IOException {
            this.a = in.readInt() - 100;
            this.b = in.readUTF();
        }
    }

    static class NonSerBase {
        int baseVal;
        NonSerBase() { this.baseVal = 77; }
        NonSerBase(int baseVal) { this.baseVal = baseVal; }
    }

    static final class SerSub extends NonSerBase implements Serializable {
        private static final long serialVersionUID = 8008L;
        int subVal;
        SerSub(int baseVal, int subVal) {
            super(baseVal);
            this.subVal = subVal;
        }
    }

    static final class NotSer {
        int v;
        NotSer(int v) { this.v = v; }
    }

    static final class HoldsNotSer implements Serializable {
        private static final long serialVersionUID = 9009L;
        NotSer bad = new NotSer(1);
    }

    static final class Node implements Serializable {
        private static final long serialVersionUID = 10010L;
        final String name;
        Node left;
        Node right;
        Node next;

        Node(String name) { this.name = name; }
    }

    enum Color { RED, GREEN, BLUE }

    static byte[] serialize(Object... objs) throws IOException {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(baos)) {
            for (Object obj : objs) {
                oos.writeObject(obj);
            }
        }
        return baos.toByteArray();
    }

    static Object deserializeOne(byte[] data) throws IOException, ClassNotFoundException {
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(data))) {
            return ois.readObject();
        }
    }

    static byte[] flipSerialVersionUid(byte[] data, String className) {
        byte[] copy = data.clone();
        byte[] needle = className.getBytes(StandardCharsets.UTF_8);
        int lenHi = (needle.length >>> 8) & 0xff;
        int lenLo = needle.length & 0xff;
        for (int i = 0; i <= copy.length - needle.length - 10; i++) {
            if ((copy[i] & 0xff) == lenHi && (copy[i + 1] & 0xff) == lenLo) {
                boolean match = true;
                for (int j = 0; j < needle.length; j++) {
                    if (copy[i + 2 + j] != needle[j]) {
                        match = false;
                        break;
                    }
                }
                if (match) {
                    copy[i + 2 + needle.length + 7] ^= 1;
                    return copy;
                }
            }
        }
        throw new IllegalStateException("class name not found in stream: " + className);
    }

    @FunctionalInterface
    interface ThrowingSupplier {
        Object get() throws Throwable;
    }

    static void show(String label, ThrowingSupplier supplier) {
        try {
            System.out.println(label + " = " + supplier.get());
        } catch (Throwable t) {
            System.out.println(label + " ! " + t.getClass().getName() + ": " + t.getMessage());
        }
    }

    public static void main(String[] args) throws Exception {
        // Basic Serializable, transient, and static fields
        Plain p = new Plain(7, 1234567890123L, 2.5, true, "hi\u00e9", new int[]{3, 4}, 99, "cache");
        byte[] pBytes = serialize(p);
        Plain.sharedStatic = 100;
        Plain p2 = (Plain) deserializeOne(pBytes);
        show("plain.primitives", () -> p2.i + "," + p2.l + "," + p2.d + "," + p2.b);
        show("plain.string", () -> p2.s);
        show("plain.array", () -> Arrays.toString(p2.arr) + ",distinct=" + (p2.arr != p.arr));
        show("plain.transient", () -> p2.temp + "," + p2.cached);
        show("plain.static", () -> Plain.sharedStatic);

        // serialVersionUID lookup and mismatch
        show("svuid.explicit", () -> ObjectStreamClass.lookup(BadVersion.class).getSerialVersionUID());
        show("svuid.auto.present", () -> ObjectStreamClass.lookup(AutoVersion.class).getSerialVersionUID() != 0L);
        byte[] bvBytes = serialize(new BadVersion(5));
        byte[] corrupted = flipSerialVersionUid(bvBytes, BadVersion.class.getName());
        show("svuid.mismatch", () -> deserializeOne(corrupted));

        // Custom readObject/writeObject
        Custom c = new Custom("ok", 3);
        Custom c2 = (Custom) deserializeOne(serialize(c));
        show("custom.ok", () -> c2.label + "," + c2.value + "," + c2.derived);
        byte[] badCustom = serialize(new Custom("neg", -1));
        show("custom.invalid", () -> deserializeOne(badCustom));

        // serialPersistentFields with PutField/GetField
        WithGetPut gp = (WithGetPut) deserializeOne(serialize(new WithGetPut("alpha", 10)));
        show("getput", () -> gp.name + "," + gp.score);

        // readResolve and writeReplace
        Singleton s2 = (Singleton) deserializeOne(serialize(Singleton.INSTANCE));
        show("readResolve.same", () -> (s2 == Singleton.INSTANCE) + "," + s2.id);
        Object rep = deserializeOne(serialize(new Alias(21)));
        show("writeReplace", () -> rep.getClass().getSimpleName() + "," + ((Replacement) rep).doubled);

        // Externalizable
        ExtItem ext = (ExtItem) deserializeOne(serialize(new ExtItem(5, "ext")));
        show("externalizable", () -> ext.a + "," + ext.b);

        // Non-Serializable superclass (no-arg constructor runs)
        SerSub sub = (SerSub) deserializeOne(serialize(new SerSub(12, 34)));
        show("nonSerBase", () -> sub.baseVal + "," + sub.subVal);

        // NotSerializableException
        show("notSer.direct", () -> serialize(new NotSer(1)));
        show("notSer.field", () -> serialize(new HoldsNotSer()));

        // Shared references and diamond graph
        Node leaf = new Node("leaf");
        Node root = new Node("root");
        root.left = leaf;
        root.right = leaf;
        Node root2 = (Node) deserializeOne(serialize(root));
        show("shared.diamond", () -> root2.left.name + "," + (root2.left == root2.right));
        root2.left.next = new Node("added");
        show("shared.mutation", () -> root2.right.next.name);

        // Top-level shared references across two writeObject calls
        byte[] twoSame = serialize(leaf, leaf);
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(twoSame))) {
            Node a = (Node) ois.readObject();
            Node b = (Node) ois.readObject();
            show("shared.topLevel", () -> (a == b) + "," + a.name);
        }

        // Self-cycle and 2-node cycle
        Node self = new Node("self");
        self.next = self;
        Node self2 = (Node) deserializeOne(serialize(self));
        show("cycle.self", () -> self2.name + "," + (self2.next == self2));

        Node n1 = new Node("n1");
        Node n2 = new Node("n2");
        n1.next = n2;
        n2.next = n1;
        Node r1 = (Node) deserializeOne(serialize(n1));
        show("cycle.pair", () -> r1.name + "->" + r1.next.name + "->" + r1.next.next.name + ",same=" + (r1.next.next == r1));

        // reset() breaks reference sharing
        ByteArrayOutputStream resetOut = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(resetOut)) {
            oos.writeObject(leaf);
            oos.reset();
            oos.writeObject(leaf);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(resetOut.toByteArray()))) {
            Node a = (Node) ois.readObject();
            Node b = (Node) ois.readObject();
            show("reset.distinct", () -> (a != b) + "," + a.name + "," + b.name);
        }

        // writeUnshared / readUnshared
        ByteArrayOutputStream unsharedOut = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(unsharedOut)) {
            oos.writeUnshared(leaf);
            oos.writeUnshared(leaf);
        }
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(unsharedOut.toByteArray()))) {
            Node a = (Node) ois.readUnshared();
            Node b = (Node) ois.readUnshared();
            show("unshared.distinct", () -> (a != b) + "," + a.name + "," + b.name);
        }
        show("readUnshared.sharedStream", () -> {
            try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(twoSame))) {
                ois.readUnshared();
                return ois.readUnshared();
            }
        });

        // Enum identity and ordered collections
        Color col = (Color) deserializeOne(serialize(Color.GREEN));
        show("enum.same", () -> (col == Color.GREEN) + "," + col.name());

        LinkedHashMap<String, List<Integer>> map = new LinkedHashMap<>();
        map.put("beta", new ArrayList<>(List.of(2, 3)));
        map.put("alpha", new ArrayList<>(List.of(1)));
        @SuppressWarnings("unchecked")
        LinkedHashMap<String, List<Integer>> map2 = (LinkedHashMap<String, List<Integer>>) deserializeOne(serialize(map));
        show("collection.linkedMap", () -> map2.getClass().getSimpleName() + ":" + map2);

        // null and EOFException
        show("null.roundTrip", () -> deserializeOne(serialize((Object) null)));
        show("eof", () -> {
            try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(serialize("one")))) {
                String first = (String) ois.readObject();
                return first + "," + ois.readObject();
            }
        });
    }
}
