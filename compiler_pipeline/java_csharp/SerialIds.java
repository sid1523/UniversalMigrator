import java.io.*;
import java.net.URI;
import java.security.MessageDigest;
import java.util.*;
import javax.tools.*;
import jdk.internal.org.objectweb.asm.*;

/** The serialVersionUID that Java computes for a class without one. It covers members that only javac adds, so the class files decide. */
final class SerialIds {
    private final List<String> sources; private final String classpath; private Map<String, byte[]> classes;
    SerialIds(List<String> sources, String classpath) { this.sources = sources; this.classpath = classpath; }

    /** Of a class of the JDK that runs the translator, or null. */
    static Long ofJdk(String name) {
        try { ObjectStreamClass c = ObjectStreamClass.lookupAny(Class.forName(name, false, ClassLoader.getPlatformClassLoader())); return c == null ? null : c.getSerialVersionUID(); }
        catch (Throwable e) { return null; }
    }
    /** Of a class of the program, or null when it cannot be known. */
    Long of(String name) {
        if (classes == null) classes = compile();
        byte[] file = classes.get(name); return file == null ? null : compute(file);
    }
    private Map<String, byte[]> compile() {
        Map<String, byte[]> made = new HashMap<>(); JavaCompiler tool = ToolProvider.getSystemJavaCompiler();
        try (StandardJavaFileManager real = tool.getStandardFileManager(d -> { }, Locale.ROOT, java.nio.charset.StandardCharsets.UTF_8);
             var memory = new ForwardingJavaFileManager<StandardJavaFileManager>(real) {
                 @Override public JavaFileObject getJavaFileForOutput(Location l, String name, JavaFileObject.Kind kind, FileObject near) {
                     return new SimpleJavaFileObject(URI.create("mem:///" + name.replace('.', '/') + kind.extension), kind) {
                         @Override public OutputStream openOutputStream() { return new ByteArrayOutputStream() { @Override public void close() { made.put(name, toByteArray()); } }; }
                     };
                 }
             }) {
            boolean good = tool.getTask(new StringWriter(), memory, d -> { }, List.of("-proc:none", "-nowarn", "-classpath", classpath), null, real.getJavaFileObjectsFromStrings(sources)).call();
            return good ? made : Map.of();
        } catch (IOException e) { return Map.of(); }
    }
    private record Member(String name, int flags, String type) { }
    private static long compute(byte[] file) {
        List<Member> fields = new ArrayList<>(), makers = new ArrayList<>(), methods = new ArrayList<>(); List<String> ups = new ArrayList<>(); boolean[] starts = {false}; int[] flags = {0}; String[] self = {null};
        new ClassReader(file).accept(new ClassVisitor(Opcodes.ASM8) {
            @Override public void visit(int version, int access, String name, String signature, String parent, String[] interfaces) { self[0] = name; flags[0] = access; for (String i : interfaces) ups.add(i.replace('/', '.')); }
            @Override public void visitInnerClass(String name, String outer, String inner, int access) { if (name.equals(self[0])) flags[0] = access; }
            @Override public FieldVisitor visitField(int access, String name, String type, String signature, Object value) { fields.add(new Member(name, access, type)); return null; }
            @Override public MethodVisitor visitMethod(int access, String name, String type, String signature, String[] thrown) {
                if (name.equals("<clinit>")) starts[0] = true; else (name.equals("<init>") ? makers : methods).add(new Member(name, access, type)); return null;
            }
        }, ClassReader.SKIP_CODE);
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream(); DataOutputStream out = new DataOutputStream(bytes);
            out.writeUTF(self[0].replace('/', '.')); int mods = flags[0] & 0x611;
            if ((mods & 0x200) != 0) mods = methods.isEmpty() ? mods & ~0x400 : mods | 0x400;
            out.writeInt(mods); Collections.sort(ups); for (String u : ups) out.writeUTF(u);
            fields.sort(Comparator.comparing(Member::name));
            for (Member f : fields) { int m = f.flags & 0xDF; if ((m & 2) == 0 || (m & 0x88) == 0) { out.writeUTF(f.name); out.writeInt(m); out.writeUTF(f.type); } }
            if (starts[0]) { out.writeUTF("<clinit>"); out.writeInt(8); out.writeUTF("()V"); }
            makers.sort(Comparator.comparing(Member::type)); methods.sort(Comparator.comparing(Member::name).thenComparing(Member::type));
            for (List<Member> all : List.of(makers, methods)) for (Member k : all) { int m = k.flags & 0xD3F; if ((m & 2) == 0) { out.writeUTF(k.name); out.writeInt(m); out.writeUTF(k.type.replace('/', '.')); } }
            byte[] sha = MessageDigest.getInstance("SHA").digest(bytes.toByteArray()); long r = 0; for (int i = 7; i >= 0; i--) r = r << 8 | sha[i] & 0xFF; return r;
        } catch (IOException | java.security.NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }
}
