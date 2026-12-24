import java.io.*;
import java.lang.reflect.*;
import java.util.*;

/** Dynamic proxies: Proxy.newProxyInstance, single and multiple interfaces,
 * Object methods, null args, InvocationHandler.invokeDefault, primitive
 * boxing/null/wrong return errors, checked vs undeclared exceptions,
 * invalid proxy arguments, reflection dispatch, and nested proxies. */
public class DynamicProxies {
    interface Greeter {
        String hello(String name);
        int ping();
        default String shout(String name) {
            return hello(name).toUpperCase(Locale.ROOT) + "!";
        }
        static String version() {
            return "v1";
        }
    }

    interface Counter {
        int add(int a, int b);
        void failChecked() throws IOException;
        void failUnchecked();
        void failError();
    }

    interface OverlapA {
        CharSequence value();
    }

    interface OverlapB {
        String value();
    }

    interface ConflictA {
        int clash();
    }

    interface ConflictB {
        String clash();
    }

    interface GenericRepo<T> {
        T echo(T item);
    }

    @FunctionalInterface
    interface ThrowingSupplier {
        Object get() throws Throwable;
    }

    static void show(String label, ThrowingSupplier supplier) {
        try {
            System.out.println(label + " = " + supplier.get());
        } catch (Throwable t) {
            String msg = t.getMessage(); System.out.println(label + " ! " + t.getClass().getName() + (t instanceof NullPointerException || msg != null && msg.contains("cannot be cast") ? "" : ": " + msg));
        }
    }

    public static void main(String[] args) throws Exception {
        ClassLoader cl = DynamicProxies.class.getClassLoader();
        List<String> log = new ArrayList<>();

        InvocationHandler handler = (proxy, method, callArgs) -> {
            log.add(method.getName() + ":" + (callArgs == null ? "null-args" : callArgs.length));
            if (method.isDefault()) {
                return InvocationHandler.invokeDefault(proxy, method, callArgs);
            }
            if (method.getDeclaringClass() == Object.class) {
                return switch (method.getName()) {
                    case "toString" -> "ProxyGreeter";
                    case "hashCode" -> 12345;
                    case "equals" -> proxy == callArgs[0];
                    default -> throw new AssertionError(method.getName());
                };
            }
            return switch (method.getName()) {
                case "hello" -> "hi " + callArgs[0];
                case "ping" -> 42;
                case "add" -> (Integer) callArgs[0] + (Integer) callArgs[1];
                case "failChecked" -> throw new IOException("disk");
                case "failUnchecked" -> throw new IllegalStateException("bad-state");
                case "failError" -> throw new AssertionError("boom");
                default -> throw new UnsupportedOperationException(method.getName());
            };
        };

        Object p = Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class, Counter.class}, handler);
        Greeter g = (Greeter) p;
        Counter c = (Counter) p;

        // Metadata and identity checks
        show("proxy.isProxy", () -> Proxy.isProxyClass(p.getClass()));
        show("proxy.nonProxy", () -> Proxy.isProxyClass(String.class));
        show("proxy.superclass", () -> p.getClass().getSuperclass().getName());
        show("proxy.interfaces", () -> Arrays.toString(Arrays.stream(p.getClass().getInterfaces()).map(Class::getSimpleName).toArray()));
        show("proxy.sameHandler", () -> Proxy.getInvocationHandler(p) == handler);
        show("proxy.getHandler.nonProxy", () -> Proxy.getInvocationHandler("not-a-proxy"));
        show("proxy.instanceof", () -> (p instanceof Greeter) + "," + (p instanceof Counter) + "," + (p instanceof Proxy));

        // Normal, null-args, default, and static interface calls
        show("call.hello", () -> g.hello("world"));
        show("call.ping", () -> c.add(19, 23) + "," + g.ping());
        show("call.default", () -> g.shout("ada"));
        show("call.static", () -> Greeter.version());

        // Object methods routed through InvocationHandler (getClass is final)
        show("obj.toString", () -> p.toString());
        show("obj.hashCode", () -> p.hashCode());
        show("obj.equalsSelf", () -> p.equals(p));
        show("obj.equalsOther", () -> p.equals("x"));
        show("log.events", () -> log);

        // Reflective dispatch through Method.invoke
        Method helloMethod = Greeter.class.getDeclaredMethod("hello", String.class);
        show("reflect.invoke", () -> helloMethod.invoke(p, "reflect"));

        // Exception propagation rules
        show("err.declaredChecked", () -> { c.failChecked(); return "unreachable"; });
        show("err.unchecked", () -> { c.failUnchecked(); return "unreachable"; });
        show("err.error", () -> { c.failError(); return "unreachable"; });

        InvocationHandler undeclared = (proxy, method, callArgs) -> {
            throw new IOException("hidden");
        };
        Greeter badChecked = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class}, undeclared);
        show("err.undeclaredChecked", () -> {
            try {
                return badChecked.hello("x");
            } catch (UndeclaredThrowableException e) {
                return "wrapped:" + e.getUndeclaredThrowable().getClass().getName() + ":" + e.getUndeclaredThrowable().getMessage();
            }
        });

        // Primitive return null and wrong return type
        InvocationHandler returnsNull = (proxy, method, callArgs) -> null;
        Greeter nullRet = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class}, returnsNull);
        show("err.nullForPrimitive", () -> nullRet.ping());
        show("ok.nullForRef", () -> nullRet.hello("x"));

        InvocationHandler returnsWrong = (proxy, method, callArgs) -> 999;
        Greeter wrongRet = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class}, returnsWrong);
        show("err.wrongReturnType", () -> wrongRet.hello("x"));

        // Overlapping compatible interfaces (covariant return type)
        Object ov = Proxy.newProxyInstance(cl, new Class<?>[]{OverlapA.class, OverlapB.class},
            (proxy, method, callArgs) -> "covariant:" + method.getDeclaringClass().getSimpleName());
        show("overlap.A", () -> ((OverlapA) ov).value());
        show("overlap.B", () -> ((OverlapB) ov).value());

        // Generic interface (erased parameter type)
        @SuppressWarnings("unchecked")
        GenericRepo<String> repo = (GenericRepo<String>) Proxy.newProxyInstance(cl, new Class<?>[]{GenericRepo.class},
            (proxy, method, callArgs) -> method.getParameterTypes()[0].getSimpleName() + ":" + callArgs[0]);
        show("generic.echo", () -> repo.echo("item"));

        // Invalid newProxyInstance arguments
        show("bad.nullHandler", () -> Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class}, null));
        show("bad.notInterface", () -> Proxy.newProxyInstance(cl, new Class<?>[]{String.class}, handler));
        show("bad.duplicate", () -> Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class, Greeter.class}, handler));
        show("bad.nullInterface", () -> Proxy.newProxyInstance(cl, new Class<?>[]{null}, handler));
        show("bad.conflictReturn", () -> Proxy.newProxyInstance(cl, new Class<?>[]{ConflictA.class, ConflictB.class}, handler));

        // Nested proxy delegating to inner proxy
        Greeter outer = (Greeter) Proxy.newProxyInstance(cl, new Class<?>[]{Greeter.class},
            (proxy, method, callArgs) -> "outer[" + method.invoke(g, callArgs) + "]");
        show("nested.hello", () -> outer.hello("nest"));
    }
}
