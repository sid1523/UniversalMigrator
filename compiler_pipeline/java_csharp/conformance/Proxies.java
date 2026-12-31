import java.io.*;
import java.lang.reflect.*;
import java.sql.SQLException;
import java.util.*;
import java.util.concurrent.Callable;

/** java.lang.reflect.Proxy conformance (JDK 17). */
public class Proxies {
    static void show(String label, Callable<Object> c) {
        try {
            Object o = c.call();
            System.out.println(label + " = " + o);
        } catch (Throwable t) {
            System.out.println(label + " ! " + t.getClass().getName()
                + (t instanceof UndeclaredThrowableException u ? " <- " + u.getUndeclaredThrowable().getClass().getName() : "")
                + (t instanceof NullPointerException || t instanceof ClassCastException || t.getMessage() == null ? "" : ": " + t.getMessage()));
        }
    }

    public interface Empty { }

    public interface Greeter {
        String greet(String name);
        void ping();
        int add(int a, int b);
        boolean flag(boolean z);
        byte asByte(byte b);
        short asShort(short s);
        char asChar(char c);
        long asLong(long l);
        float asFloat(float f);
        double asDouble(double d);
        default String hello() { return "default-hello"; }
        static String helper() { return "static-helper"; }
    }

    public interface First {
        String shared(int x);
        Object cov();
        void risky() throws IOException, SQLException;
    }

    public interface Second {
        String shared(int x);
        String cov();
        void risky() throws FileNotFoundException, IOException;
    }

    public interface BadRetA { int num(); }
    public interface BadRetB { long num(); }
    public interface BadRetC { void num(); }

    public interface WithObjectMethods {
        @Override String toString();
        @Override int hashCode();
        @Override boolean equals(Object o);
    }

    interface NonPublic {
        String secret();
    }

    static class RecordingHandler implements InvocationHandler, Serializable {
        private static final long serialVersionUID = 201L;
        transient List<String> log = new ArrayList<>();
        Object returnValue;
        Throwable toThrow;
        @Override public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
            if (log != null) {
                log.add(method.getDeclaringClass().getSimpleName() + "." + method.getName()
                    + "(args=" + (args == null ? "null" : Arrays.toString(args)) + ")");
            }
            if (toThrow != null) throw toThrow;
            if (returnValue != null && returnValue.equals("<self>")) return proxy;
            if (returnValue != null) return returnValue;
            Class<?> rt = method.getReturnType();
            if (rt == String.class) return "from-handler:" + method.getName();
            if (rt == int.class) return 42;
            if (rt == boolean.class) return true;
            if (rt == byte.class) return (byte) 7;
            if (rt == short.class) return (short) 8;
            if (rt == char.class) return 'Z';
            if (rt == long.class) return 99L;
            if (rt == float.class) return 1.5f;
            if (rt == double.class) return 2.5d;
            return null;
        }
    }

    public static void main(String[] args) throws Exception {
        ClassLoader cl = Proxies.class.getClassLoader();
        RecordingHandler h = new RecordingHandler();

        // 1. Validation & edge cases
        show("nullHandler", () -> Proxy.newProxyInstance(cl, new Class<?>[] { Greeter.class }, null));
        show("nullInterfaces", () -> Proxy.newProxyInstance(cl, null, h));
        show("nullEntry", () -> Proxy.newProxyInstance(cl, new Class<?>[] { null }, h));
        show("notInterface", () -> Proxy.newProxyInstance(cl, new Class<?>[] { String.class }, h));
        show("primitive", () -> Proxy.newProxyInstance(cl, new Class<?>[] { int.class }, h));
        show("repeated", () -> Proxy.newProxyInstance(cl, new Class<?>[] { Empty.class, Empty.class }, h));
        show("badRetIntLong", () -> Proxy.getProxyClass(cl, BadRetA.class, BadRetB.class));
        show("badRetIntVoid", () -> Proxy.getProxyClass(cl, BadRetA.class, BadRetC.class));

        // 2. Empty interface list is valid
        Object emptyProxy = Proxy.newProxyInstance(cl, new Class<?>[0], h);
        show("emptyProxy", () -> Proxy.isProxyClass(emptyProxy.getClass()) + " ifaces=" + emptyProxy.getClass().getInterfaces().length + " str=" + emptyProxy);

        // 3. Metadata, caching, and interface order sensitivity
        Class<?> c1 = Proxy.getProxyClass(cl, First.class, Second.class);
        Class<?> c2 = Proxy.getProxyClass(cl, First.class, Second.class);
        Class<?> c3 = Proxy.getProxyClass(cl, Second.class, First.class);
        show("cacheAndOrder", () -> "same=" + (c1 == c2) + " diffOrder=" + (c1 != c3)
            + " super=" + c1.getSuperclass().getName()
            + " mods=" + c1.getModifiers()
            + " isProxy=" + Proxy.isProxyClass(c1)
            + " isProxyBase=" + Proxy.isProxyClass(Proxy.class)
            + " ifaces=" + Arrays.stream(c1.getInterfaces()).map(Class::getSimpleName).toList());
        show("isProxyNull", () -> Proxy.isProxyClass(null));
        show("getHandlerNull", () -> Proxy.getInvocationHandler(null));
        show("getHandlerNonProxy", () -> Proxy.getInvocationHandler("not-a-proxy"));

        // 4. First interface wins for shared method; args == null for 0-arg methods
        First fs = (First) Proxy.newProxyInstance(cl, new Class<?>[] { First.class, Second.class }, h);
        Second sf = (Second) Proxy.newProxyInstance(cl, new Class<?>[] { Second.class, First.class }, h);
        h.log.clear();
        fs.shared(5);
        sf.shared(6);
        show("firstWins", () -> h.log.toString());
        show("handlerIdentity", () -> Proxy.getInvocationHandler(fs) == h);

        // 5. All primitive argument boxing & return unboxing + void
        Greeter g = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[] { Greeter.class }, h);
        h.log.clear();
        show("prims", () -> g.greet("hi") + " " + g.add(1, 2) + " " + g.flag(false) + " " + g.asByte((byte) 1)
            + " " + g.asShort((short) 2) + " " + g.asChar('a') + " " + g.asLong(3L) + " " + g.asFloat(4f) + " " + g.asDouble(5d));
        g.ping();
        show("defaultDispatched", g::hello);
        show("zeroArgsIsNull", () -> h.log.stream().filter(s -> s.contains("ping") || s.contains("hello")).toList());
        show("staticNotProxied", Greeter::helper);

        // 6. Object method dispatch (equals, hashCode, toString)
        h.log.clear();
        h.returnValue = null;
        show("objToString", g::toString);
        h.returnValue = 12345;
        show("objHash", g::hashCode);
        h.returnValue = Boolean.TRUE;
        show("objEquals", () -> g.equals("anything"));
        show("objDeclaring", () -> h.log.toString());

        // 7. Return value error checks (null for primitive, wrong wrapper, wrong ref)
        h.returnValue = null;
        InvocationHandler nullRet = (p, m, a) -> null;
        Greeter gNull = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[] { Greeter.class }, nullRet);
        show("nullForInt", () -> gNull.add(1, 2));
        show("nullForVoid", () -> { gNull.ping(); return "ok"; });
        InvocationHandler shortRet = (p, m, a) -> (short) 5;
        Greeter gShort = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[] { Greeter.class }, shortRet);
        show("shortForInt", () -> gShort.add(1, 2));
        InvocationHandler intRet = (p, m, a) -> 5;
        Greeter gInt = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[] { Greeter.class }, intRet);
        show("intForString", () -> gInt.greet("x"));

        // 8. Checked exception intersection + UndeclaredThrowableException + unchecked passthrough
        h.returnValue = null;
        h.toThrow = new IOException("io-ok");
        show("throwIO", () -> { fs.risky(); return "bad"; });
        h.toThrow = new FileNotFoundException("fnf-ok");
        show("throwFNF", () -> { fs.risky(); return "bad"; });
        h.toThrow = new SQLException("sql-undeclared");
        show("throwSQL", () -> { fs.risky(); return "bad"; });
        h.toThrow = new IllegalStateException("rte-ok");
        show("throwRTE", () -> { fs.risky(); return "bad"; });
        h.toThrow = new AssertionError("err-ok");
        show("throwErr", () -> { fs.risky(); return "bad"; });
        h.toThrow = null;

        // 9. Covariant return type across interfaces
        InvocationHandler covH = (p, m, a) -> "covariant";
        Object covProxy = Proxy.newProxyInstance(cl, new Class<?>[] { First.class, Second.class }, covH);
        show("covariant", () -> ((First) covProxy).cov() + "," + ((Second) covProxy).cov());

        // 10. Interface redeclaring Object methods
        WithObjectMethods wom = (WithObjectMethods) Proxy.newProxyInstance(cl, new Class<?>[] { WithObjectMethods.class }, h);
        h.log.clear();
        h.returnValue = "wom-str";
        show("redeclaredObj", () -> wom.toString() + " " + h.log);
        h.returnValue = null;

        // 11. Proxy passed as `proxy` argument equals itself
        InvocationHandler selfH = (p, m, a) -> m.getName().equals("equals") ? Boolean.valueOf(p == a[0]) : "self";
        Empty selfP = (Empty) Proxy.newProxyInstance(cl, new Class<?>[] { Empty.class }, selfH);
        show("selfArg", () -> selfP.equals(selfP) + " " + selfP.equals(emptyProxy));

        // 12. InvocationHandler.invokeDefault (JDK 16+)
        Method helloMethod = Greeter.class.getMethod("hello");
        InvocationHandler defH = (p, m, a) -> InvocationHandler.invokeDefault(p, m, a);
        Greeter gDef = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[] { Greeter.class }, defH);
        show("invokeDefault", gDef::hello);

        // 13. Non-public interface proxy package & modifiers
        Class<?> npCls = Proxy.getProxyClass(cl, NonPublic.class);
        show("nonPublicPkg", () -> "samePkg=" + npCls.getPackageName().equals(NonPublic.class.getPackageName())
            + " isPublic=" + Modifier.isPublic(npCls.getModifiers())
            + " isFinal=" + Modifier.isFinal(npCls.getModifiers()));
        show("nonPublicCall", () -> ((NonPublic) Proxy.newProxyInstance(cl, new Class<?>[] { NonPublic.class }, h)).secret());

        // 14. Serialization round-trip of a proxy instance
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (ObjectOutputStream oos = new ObjectOutputStream(bos)) {
            oos.writeObject(fs);
        }
        Object restored;
        try (ObjectInputStream ois = new ObjectInputStream(new ByteArrayInputStream(bos.toByteArray()))) {
            restored = ois.readObject();
        }
        First rfs = (First) restored;
        show("proxySer", () -> Proxy.isProxyClass(restored.getClass()) + " " + rfs.shared(9));
    }
}
