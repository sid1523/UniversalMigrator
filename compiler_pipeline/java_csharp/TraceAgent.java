import java.io.*;
import java.lang.instrument.*;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.ProtectionDomain;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import jdk.internal.org.objectweb.asm.*;
import jdk.internal.org.objectweb.asm.Type;

/**
 * Records what every migrated method received, returned and changed while a program runs on the real JVM.
 * runtime/trace.txt computes the same digests inside the generated C#, so the two runs can be compared call by call.
 * Agent argument: METHODS|OUTPUT. METHODS lists "C class" and "M class#signature" lines written by the translator.
 */
public final class TraceAgent {
    static final Set<String> classes = new HashSet<>(), methods = new HashSet<>();
    static final Map<String, Row> rows = new ConcurrentHashMap<>();
    static final ThreadLocal<int[]> busy = ThreadLocal.withInitial(() -> new int[2]);   // {inside a digest, remaining budget}
    static final class Row { long calls, in, out; final long[] ins = new long[KEEP], outs = new long[KEEP]; }
    static final int KEEP = 16;

    public static void premain(String argument, Instrumentation instrumentation) throws IOException {
        String[] files = argument.split("\\|");
        for (String l : Files.readAllLines(Path.of(files[0]), StandardCharsets.UTF_8)) if (l.startsWith("C ")) classes.add(l.substring(2)); else if (l.startsWith("M ")) methods.add(l.substring(2));
        Runtime.getRuntime().addShutdownHook(new Thread(() -> save(Path.of(files[1]))));
        instrumentation.addTransformer(new ClassFileTransformer() {
            @Override public byte[] transform(ClassLoader loader, String name, Class<?> old, ProtectionDomain domain, byte[] code) {
                if (name == null || !classes.contains(name.replace('/', '.'))) return null;
                try { return rewrite(code); } catch (Throwable e) { e.printStackTrace(); Runtime.getRuntime().halt(71); return null; }
            }
        });
    }
    static String signature(String owner, String name, String descriptor) {
        StringJoiner s = new StringJoiner(",", owner.replace('/', '.') + "#" + name + "(", ")");
        for (Type t : Type.getArgumentTypes(descriptor)) s.add(t.getClassName());
        return s.toString().replace('$', '.');
    }

    /** Moves each traced body to a private method and puts a recording wrapper in its place. */
    static byte[] rewrite(byte[] code) {
        ClassReader reader = new ClassReader(code); ClassWriter writer = new ClassWriter(ClassWriter.COMPUTE_MAXS);
        reader.accept(new ClassVisitor(Opcodes.ASM8, writer) {
            String owner; boolean itf;
            @Override public void visitPermittedSubclassExperimental(String sub) { }   // the recorded copy need not stay sealed
            @Override public void visit(int v, int access, String name, String sig, String sup, String[] ifs) { owner = name; itf = (access & Opcodes.ACC_INTERFACE) != 0; super.visit(v, access, name, sig, sup, ifs); }
            @Override public MethodVisitor visitMethod(int access, String name, String desc, String sig, String[] thrown) {
                String id = signature(owner, name, desc);
                if ((access & (Opcodes.ACC_ABSTRACT | Opcodes.ACC_NATIVE | Opcodes.ACC_SYNTHETIC)) != 0 || !methods.contains(id)) return clocked(super.visitMethod(access, name, desc, sig, thrown));
                boolean stat = (access & Opcodes.ACC_STATIC) != 0; String body = name + "$traced"; Type[] ps = Type.getArgumentTypes(desc); Type ret = Type.getReturnType(desc);
                MethodVisitor m = super.visitMethod(access, name, desc, sig, thrown); m.visitCode();   // all modifiers stay: a serialVersionUID covers them
                int next = stat ? 0 : 1; for (Type p : ps) next += p.getSize(); int array = next, call = next + 1, result = next + 3;
                push(m, ps.length + (stat ? 0 : 1)); m.visitTypeInsn(Opcodes.ANEWARRAY, "java/lang/Object");
                if (!stat) { m.visitInsn(Opcodes.DUP); push(m, 0); m.visitVarInsn(Opcodes.ALOAD, 0); m.visitInsn(Opcodes.AASTORE); }
                int at = stat ? 0 : 1; for (int i = 0; i < ps.length; i++) { m.visitInsn(Opcodes.DUP); push(m, i + (stat ? 0 : 1)); m.visitVarInsn(ps[i].getOpcode(Opcodes.ILOAD), at); box(m, ps[i]); m.visitInsn(Opcodes.AASTORE); at += ps[i].getSize(); }
                m.visitVarInsn(Opcodes.ASTORE, array); m.visitLdcInsn(id); m.visitVarInsn(Opcodes.ALOAD, array);
                m.visitMethodInsn(Opcodes.INVOKESTATIC, "TraceAgent", "enter", "(Ljava/lang/String;[Ljava/lang/Object;)J", false); m.visitVarInsn(Opcodes.LSTORE, call);
                Label from = new Label(), to = new Label(), handler = new Label(); m.visitTryCatchBlock(from, to, handler, "java/lang/Throwable"); m.visitLabel(from);
                if (!stat) m.visitVarInsn(Opcodes.ALOAD, 0); at = stat ? 0 : 1; for (Type p : ps) { m.visitVarInsn(p.getOpcode(Opcodes.ILOAD), at); at += p.getSize(); }
                m.visitMethodInsn(stat ? Opcodes.INVOKESTATIC : Opcodes.INVOKESPECIAL, owner, body, desc, itf); m.visitLabel(to);
                if (ret.getSort() == Type.VOID) m.visitInsn(Opcodes.ACONST_NULL); else { m.visitVarInsn(ret.getOpcode(Opcodes.ISTORE), result); m.visitVarInsn(ret.getOpcode(Opcodes.ILOAD), result); box(m, ret); }
                leave(m, id, array, call); if (ret.getSort() != Type.VOID) m.visitVarInsn(ret.getOpcode(Opcodes.ILOAD), result); m.visitInsn(ret.getOpcode(Opcodes.IRETURN));
                m.visitLabel(handler); List<Object> locals = new ArrayList<>(); if (!stat) locals.add(owner); for (Type p : ps) locals.add(frame(p)); locals.add("[Ljava/lang/Object;"); locals.add(Opcodes.LONG);
                m.visitFrame(Opcodes.F_NEW, locals.size(), locals.toArray(), 1, new Object[]{"java/lang/Throwable"});
                m.visitInsn(Opcodes.DUP); leave(m, id, array, call); m.visitInsn(Opcodes.ATHROW); m.visitMaxs(0, 0); m.visitEnd();
                return new MethodVisitor(Opcodes.ASM8, clocked(super.visitMethod(access & ~(Opcodes.ACC_PUBLIC | Opcodes.ACC_PROTECTED | Opcodes.ACC_FINAL | Opcodes.ACC_VARARGS) | Opcodes.ACC_PRIVATE, body, desc, sig, thrown))) {   // annotations stay with the method that keeps its name
                    @Override public void visitAnnotableParameterCount(int count, boolean seen) { m.visitAnnotableParameterCount(count, seen); }
                    @Override public jdk.internal.org.objectweb.asm.AnnotationVisitor visitParameterAnnotation(int at, String type, boolean seen) { return m.visitParameterAnnotation(at, type, seen); }
                    @Override public jdk.internal.org.objectweb.asm.AnnotationVisitor visitAnnotation(String type, boolean seen) { return m.visitAnnotation(type, seen); }
                };
            }
        }, ClassReader.EXPAND_FRAMES);
        return writer.toByteArray();
    }
    /** Both recorded runs see the same clock, so that what is derived from it can be compared. */
    static MethodVisitor clocked(MethodVisitor m) {
        return new MethodVisitor(Opcodes.ASM8, m) {
            @Override public void visitMethodInsn(int op, String owner, String name, String desc, boolean itf) {
                if (owner.equals("java/lang/Class") && name.equals("getDeclaredMethods")) { super.visitMethodInsn(Opcodes.INVOKESTATIC, "TraceAgent", "declaredMethods", "(Ljava/lang/Class;)[Ljava/lang/reflect/Method;", false); return; }
                boolean clock = owner.equals("java/lang/System") && (name.equals("currentTimeMillis") || name.equals("nanoTime") || name.equals("identityHashCode")); super.visitMethodInsn(op, clock ? "TraceAgent" : owner, name, desc, itf);
            }
        };
    }
    static final java.util.concurrent.atomic.AtomicLong ticks = new java.util.concurrent.atomic.AtomicLong();
    public static long currentTimeMillis() { return 1700000000000L + ticks.incrementAndGet(); }
    public static int identityHashCode(Object o) { return o == null ? 0 : 42; }
    public static long nanoTime() { return ticks.incrementAndGet() * 1000000L; }
    static void leave(MethodVisitor m, String id, int array, int call) {
        m.visitLdcInsn(id); m.visitVarInsn(Opcodes.ALOAD, array); m.visitVarInsn(Opcodes.LLOAD, call);
        m.visitMethodInsn(Opcodes.INVOKESTATIC, "TraceAgent", "leave", "(Ljava/lang/Object;Ljava/lang/String;[Ljava/lang/Object;J)V", false);
    }
    static void push(MethodVisitor m, int n) { if (n <= 5) m.visitInsn(Opcodes.ICONST_0 + n); else m.visitIntInsn(Opcodes.SIPUSH, n); }
    static Object frame(Type t) {
        return switch (t.getSort()) { case Type.LONG -> Opcodes.LONG; case Type.DOUBLE -> Opcodes.DOUBLE; case Type.FLOAT -> Opcodes.FLOAT; case Type.OBJECT, Type.ARRAY -> t.getInternalName(); default -> Opcodes.INTEGER; };
    }
    static void box(MethodVisitor m, Type t) {
        String b = switch (t.getSort()) { case Type.BOOLEAN -> "Boolean"; case Type.CHAR -> "Character"; case Type.BYTE -> "Byte"; case Type.SHORT -> "Short"; case Type.INT -> "Integer"; case Type.LONG -> "Long"; case Type.FLOAT -> "Float"; case Type.DOUBLE -> "Double"; default -> null; };
        if (b != null) m.visitMethodInsn(Opcodes.INVOKESTATIC, "java/lang/" + b, "valueOf", "(" + t.getDescriptor() + ")Ljava/lang/" + b + ";", false);
    }

    // ---- called from instrumented code -----------------------------------------------------------
    /** The methods the program wrote, without the ones this agent adds. */
    public static java.lang.reflect.Method[] declaredMethods(Class<?> c) { return Arrays.stream(c.getDeclaredMethods()).filter(m -> !m.getName().endsWith("$traced")).toArray(java.lang.reflect.Method[]::new); }
    public static long enter(String id, Object[] values) {
        if (busy.get()[0] != 0) return -1;
        Row r = rows.computeIfAbsent(id, k -> new Row()); long n; synchronized (r) { n = r.calls++; }
        if (n >= 100 && n % 1009 != 0) return -1;
        long h = digest(17, null, values, false); synchronized (r) { r.in += h; if (n < KEEP) r.ins[(int) n] = h; }
        return n;
    }
    public static void leave(Object result, String id, Object[] values, long n) {
        if (n < 0 || busy.get()[0] != 0) return;
        Row r = rows.get(id); long h = digest(19, result, values, true); synchronized (r) { r.out += h; if (n < KEEP) r.outs[(int) n] = h; }
    }
    static long digest(long h, Object result, Object[] values, boolean out) {
        int[] b = busy.get(); b[0] = 1;
        try { b[1] = 160; if (out) h = mix(h, hash(result, 3)); for (Object v : values) { b[1] = 160; h = mix(h, hash(v, 3)); } return h; } finally { b[0] = 0; }
    }
    static long mix(long h, long v) { h = (h ^ v) * 1099511628211L; return h ^ h >>> 29; }
    static long text(CharSequence s) { long h = 7; int n = Math.min(s.length(), 2000); for (int i = 0; i < n; i++) h = mix(h, s.charAt(i)); return mix(h, s.length()); }
    static long hash(Object o, int depth) {
        if (o == null) return 11;
        if (--busy.get()[1] < 0) return 12;
        if (o instanceof String s) return mix(1, text(s));
        if (o instanceof Boolean b) return mix(2, b ? 1 : 0);
        if (o instanceof Character c) return mix(3, c);
        if (o instanceof Byte || o instanceof Short || o instanceof Integer || o instanceof Long) return mix(4, ((Number) o).longValue());
        if (o instanceof Float f) return mix(5, Float.floatToIntBits(f));
        if (o instanceof Double d) return mix(6, Double.doubleToLongBits(d));
        Class<?> c = o.getClass();
        if (c.isArray()) {
            int n = Array.getLength(o); long h = mix(7, n); boolean prim = c.getComponentType().isPrimitive(); if (!prim && depth <= 0) return h;
            for (int i = 0; i < Math.min(n, prim ? 128 : 64); i++) { if (prim) busy.get()[1]++; h = mix(h, hash(Array.get(o, i), depth - 1)); } return h;
        }
        if (o instanceof Throwable) return mix(8, text(c.getName()));
        if (o instanceof Enum<?> e) return mix(9, text(e.name()));
        if (classes.contains(c.getName())) {
            long h = mix(10, text(c.getName())); if (depth <= 0) return h;
            for (Class<?> k = c; k != null && classes.contains(k.getName()); k = k.getSuperclass()) for (Field f : fields(k)) try { h = mix(mix(h, text(f.getName())), hash(f.get(o), depth - 1)); } catch (IllegalAccessException e) { throw new IllegalStateException(e); }
            return h;
        }
        if (!c.getName().startsWith("java.")) return 13;
        try {
            if (o instanceof Number || o instanceof CharSequence) return mix(14, text(o.toString()));
            if (o instanceof Collection<?> x) {
                int n = x.size(); long h = mix(15, n); if (depth <= 0) return h;
                if (o instanceof Set<?>) { long s = 0; if (n <= 64) for (Object v : x) { busy.get()[1] = 160; s += hash(v, 1); } busy.get()[1] = 160; return mix(h, s); }
                int i = 0; for (Object v : x) { if (i++ == 64) break; h = mix(h, hash(v, depth - 1)); } return h;
            }
            if (o instanceof Map<?, ?> x) {
                int n = x.size(); long h = mix(16, n), s = 0; if (depth <= 0 || n > 64) return h;
                for (Map.Entry<?, ?> v : x.entrySet()) { busy.get()[1] = 160; s += mix(hash(v.getKey(), 1), hash(v.getValue(), 1)); } busy.get()[1] = 160; return mix(h, s);
            }
        } catch (RuntimeException e) { return 14; }
        return 13;
    }
    static final Map<Class<?>, Field[]> known = new ConcurrentHashMap<>();
    static Field[] fields(Class<?> c) {
        return known.computeIfAbsent(c, k -> { List<Field> r = new ArrayList<>(); for (Field f : k.getDeclaredFields()) if (!f.isSynthetic() && !Modifier.isStatic(f.getModifiers())) { f.setAccessible(true); r.add(f); } r.sort(Comparator.comparing(Field::getName)); return r.toArray(new Field[0]); });
    }
    static void save(Path file) {
        busy.get()[0] = 1; StringBuilder b = new StringBuilder();
        for (Map.Entry<String, Row> e : new TreeMap<>(rows).entrySet()) { Row r = e.getValue(); synchronized (r) { b.append(e.getKey()).append('\t').append(r.calls).append('\t').append(r.in).append('\t').append(r.out).append('\t'); for (int i = 0; i < Math.min(KEEP, r.calls); i++) b.append(i == 0 ? "" : ",").append(r.ins[i]).append(':').append(r.outs[i]); b.append('\n'); } }
        try { Files.writeString(file, b.toString()); } catch (IOException e) { e.printStackTrace(); }
    }
}
