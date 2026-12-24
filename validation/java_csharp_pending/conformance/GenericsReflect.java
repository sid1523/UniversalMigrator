import java.lang.annotation.*;
import java.lang.reflect.*;
import java.util.*;

/** Generic types read by reflection: ParameterizedType (including owner type),
 * TypeVariable (multi-bound and recursive), WildcardType, GenericArrayType,
 * generic superclass/interfaces, bridge methods, type tokens, AnnotatedType. */
public class GenericsReflect {
    @Retention(RetentionPolicy.RUNTIME)
    @Target(ElementType.TYPE_USE)
    @interface Marker {}

    static class Outer<A> {
        class Inner<B extends Number & Comparable<B>> {
            public Map<A, ? super B> pair;
            public B[] arr;
        }
    }

    static class Box<T> implements Comparable<Box<T>> {
        public T value;
        public List<? extends T> upper;
        public List<? super T> lower;
        public List<?> unbounded;
        public T[] items;
        public List<String>[] lists;
        public Map<String, ? extends Number>[][] matrix;

        @Override
        public int compareTo(Box<T> other) {
            return 0;
        }
    }

    static class StringBox extends Box<String> {}

    static class RawBox extends Box {}

    static class Bounded<T extends Number & Comparable<T>> {
        public <U extends T, E extends Exception> Map<String, List<? extends U>> compute(U u, T[] ts) throws E {
            return Collections.emptyMap();
        }
        public @Marker List<@Marker ? extends @Marker Number> annotatedRet() {
            return Collections.emptyList();
        }
    }

    record TypedPair<K, V>(K key, List<V> values) {}

    static abstract class TypeRef<T> {
        Type captured() {
            return ((ParameterizedType) getClass().getGenericSuperclass()).getActualTypeArguments()[0];
        }
    }

    interface GenericIface<X> {
        X get();
    }

    static class Impl implements GenericIface<Integer> {
        @Override
        public Integer get() { return 1; }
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

    static String describeType(Type t) {
        return describeType(t, new HashSet<>());
    }

    static String describeType(Type t, Set<String> active) {
        if (t == null) return "null";
        if (t instanceof Class<?> c) {
            if (c.isArray()) return "Class(" + describeType(c.getComponentType(), active) + "[])";
            return "Class(" + (c.getDeclaringClass() != null ? c.getDeclaringClass().getSimpleName() + "." : "") + c.getSimpleName() + ")";
        }
        if (t instanceof ParameterizedType pt) {
            String owner = pt.getOwnerType() == null ? "null" : describeType(pt.getOwnerType(), active);
            StringBuilder args = new StringBuilder();
            Type[] actuals = pt.getActualTypeArguments();
            for (int i = 0; i < actuals.length; i++) {
                if (i > 0) args.append(",");
                args.append(describeType(actuals[i], active));
            }
            return "Param(raw=" + describeType(pt.getRawType(), active) + ",owner=" + owner + ",args=[" + args + "])";
        }
        if (t instanceof TypeVariable<?> tv) {
            GenericDeclaration gd = tv.getGenericDeclaration();
            String decl = gd instanceof Class<?> c ? c.getSimpleName()
                : gd instanceof Method m ? m.getDeclaringClass().getSimpleName() + "." + m.getName()
                : gd instanceof Constructor<?> ct ? ct.getDeclaringClass().getSimpleName() + ".<init>"
                : String.valueOf(gd);
            String key = decl + ":" + tv.getName();
            if (!active.add(key)) {
                return "TypeVarRef(" + key + ")";
            }
            try {
                StringBuilder bounds = new StringBuilder();
                Type[] bs = tv.getBounds();
                for (int i = 0; i < bs.length; i++) {
                    if (i > 0) bounds.append("&");
                    bounds.append(describeType(bs[i], active));
                }
                return "TypeVar(" + key + ",bounds=[" + bounds + "])";
            } finally {
                active.remove(key);
            }
        }
        if (t instanceof WildcardType wt) {
            StringBuilder up = new StringBuilder();
            for (int i = 0; i < wt.getUpperBounds().length; i++) {
                if (i > 0) up.append("&");
                up.append(describeType(wt.getUpperBounds()[i], active));
            }
            StringBuilder lo = new StringBuilder();
            for (int i = 0; i < wt.getLowerBounds().length; i++) {
                if (i > 0) lo.append("&");
                lo.append(describeType(wt.getLowerBounds()[i], active));
            }
            return "Wild(upper=[" + up + "],lower=[" + lo + "])";
        }
        if (t instanceof GenericArrayType gat) {
            return "GenArray(" + describeType(gat.getGenericComponentType(), active) + ")";
        }
        return "Other(" + t.getTypeName() + ")";
    }

    static String describeAnnotated(AnnotatedType at) {
        String anns = Arrays.stream(at.getAnnotations())
            .map(a -> "@" + a.annotationType().getSimpleName() + " ")
            .sorted()
            .reduce("", (a, b) -> a + b);
        if (at instanceof AnnotatedParameterizedType apt) {
            StringBuilder sb = new StringBuilder();
            AnnotatedType[] args = apt.getAnnotatedActualTypeArguments();
            for (int i = 0; i < args.length; i++) {
                if (i > 0) sb.append(",");
                sb.append(describeAnnotated(args[i]));
            }
            return anns + apt.getType().getTypeName().replaceAll("<.*>", "") + "<" + sb + ">";
        }
        if (at instanceof AnnotatedWildcardType awt) {
            StringBuilder up = new StringBuilder();
            for (int i = 0; i < awt.getAnnotatedUpperBounds().length; i++) {
                if (i > 0) up.append("&");
                up.append(describeAnnotated(awt.getAnnotatedUpperBounds()[i]));
            }
            return anns + "? extends " + up;
        }
        return anns + describeType(at.getType());
    }

    public static void main(String[] args) throws Exception {
        // Class type parameters and bounds
        show("box.typeParams", () -> Arrays.toString(Arrays.stream(Box.class.getTypeParameters()).map(GenericsReflect::describeType).toArray()));
        show("bounded.typeParams", () -> Arrays.toString(Arrays.stream(Bounded.class.getTypeParameters()).map(GenericsReflect::describeType).toArray()));

        // Fields: generic vs erased
        for (String name : new String[]{"value", "upper", "lower", "unbounded", "items", "lists", "matrix"}) {
            Field f = Box.class.getDeclaredField(name);
            show("box.field." + name, () -> "erased=" + f.getType().getSimpleName() + "|generic=" + describeType(f.getGenericType()));
        }

        // Nested generic owner type
        Field pair = Outer.Inner.class.getDeclaredField("pair");
        Field arr = Outer.Inner.class.getDeclaredField("arr");
        show("outerInner.pair", () -> describeType(pair.getGenericType()));
        show("outerInner.arr", () -> describeType(arr.getGenericType()));

        // Generic superclass and interfaces
        show("stringBox.super", () -> describeType(StringBox.class.getGenericSuperclass()));
        show("rawBox.super", () -> describeType(RawBox.class.getGenericSuperclass()));
        show("box.interfaces", () -> Arrays.toString(Arrays.stream(Box.class.getGenericInterfaces()).map(GenericsReflect::describeType).toArray()));
        show("object.super", () -> describeType(Object.class.getGenericSuperclass()));
        show("iface.super", () -> describeType(GenericIface.class.getGenericSuperclass()));
        show("impl.interfaces", () -> Arrays.toString(Arrays.stream(Impl.class.getGenericInterfaces()).map(GenericsReflect::describeType).toArray()));

        // Method type params, generic return, generic params, generic throws
        Method compute = Bounded.class.getDeclaredMethod("compute", Number.class, Number[].class);
        show("compute.typeParams", () -> Arrays.toString(Arrays.stream(compute.getTypeParameters()).map(GenericsReflect::describeType).toArray()));
        show("compute.return", () -> describeType(compute.getGenericReturnType()));
        show("compute.params", () -> Arrays.toString(Arrays.stream(compute.getGenericParameterTypes()).map(GenericsReflect::describeType).toArray()));
        show("compute.throws", () -> Arrays.toString(Arrays.stream(compute.getGenericExceptionTypes()).map(GenericsReflect::describeType).toArray()));

        // Bridge method visibility (sorted deterministically)
        List<String> implMethods = new ArrayList<>();
        for (Method m : Impl.class.getDeclaredMethods()) {
            implMethods.add(m.getName() + "()->" + m.getReturnType().getSimpleName()
                + ",bridge=" + m.isBridge() + ",synth=" + m.isSynthetic());
        }
        Collections.sort(implMethods);
        show("impl.methods", () -> implMethods);

        // Runtime type erasure vs anonymous subclass type token
        List<String> runtimeList = new ArrayList<>();
        show("erasure.runtimeClass", () -> runtimeList.getClass().getSimpleName() + ":" + Arrays.toString(Arrays.stream(runtimeList.getClass().getTypeParameters()).map(TypeVariable::getName).toArray()));
        Type token = new TypeRef<Map<String, List<? extends Number>>>() {}.captured();
        show("typeToken", () -> describeType(token));

        // Record component generic types
        RecordComponent[] rcs = TypedPair.class.getRecordComponents();
        for (RecordComponent rc : rcs) {
            show("record." + rc.getName(), () -> "erased=" + rc.getType().getSimpleName() + "|generic=" + describeType(rc.getGenericType()));
        }

        // AnnotatedType on generic return type
        Method annRet = Bounded.class.getDeclaredMethod("annotatedRet");
        show("annotatedRet", () -> describeAnnotated(annRet.getAnnotatedReturnType()));
    }
}
