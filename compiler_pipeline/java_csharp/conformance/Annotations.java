import java.lang.annotation.*;
import java.lang.reflect.*;
import java.util.*;
import java.util.concurrent.Callable;

/** Reading annotation contents by reflection conformance (JDK 17). */
public class Annotations {
    static void show(String label, Callable<Object> c) {
        try {
            Object o = c.call();
            System.out.println(label + " = " + o);
        } catch (Throwable t) {
            System.out.println(label + " ! " + t.getClass().getName() + (t.getMessage() == null ? "" : ": " + t.getMessage()));
        }
    }

    public enum Level { LOW, HIGH }

    @Retention(RetentionPolicy.SOURCE)
    public @interface SourceOnly { String value() default "src"; }

    @Retention(RetentionPolicy.CLASS)
    public @interface ClassOnly { String value() default "cls"; }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface Mark { }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface Single { String value(); }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface Inner { int id(); String note() default "def"; }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface Rich {
        boolean z() default true;
        byte b() default (byte) 0x7f;
        short s() default -12;
        char c() default '\n';
        int i() default 42;
        long j() default 9999999999L;
        float f() default -0.0f;
        double d() default Double.NaN;
        String t() default "a\"b\\c\n";
        Class<?> k() default int[].class;
        Level e() default Level.HIGH;
        Inner n() default @Inner(id = 7);
        int[] ia() default { 1, 2, 3 };
        String[] ta() default { "x", "y" };
        Class<?>[] ka() default { String.class, void.class };
        Level[] ea() default { Level.LOW, Level.HIGH };
        Inner[] nn() default { @Inner(id = 1), @Inner(id = 2, note = "two") };
    }

    @Inherited
    @Retention(RetentionPolicy.RUNTIME)
    public @interface InheritedTag { String value(); }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface NonInheritedTag { String value(); }

    @Repeatable(Tags.class)
    @Inherited
    @Retention(RetentionPolicy.RUNTIME)
    public @interface Tag { String value(); }

    @Inherited
    @Retention(RetentionPolicy.RUNTIME)
    public @interface Tags { Tag[] value(); }

    @Repeatable(LocalTags.class)
    @Retention(RetentionPolicy.RUNTIME)
    public @interface LocalTag { String value(); }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface LocalTags { LocalTag[] value(); }

    @Retention(RetentionPolicy.RUNTIME)
    public @interface SpecialFloats { float f(); double d(); }

    @SourceOnly
    @ClassOnly
    @Mark
    @Single("hello")
    @Rich
    @InheritedTag("base")
    @NonInheritedTag("base-only")
    @Tag("t1")
    @Tag("t2")
    public static class Base {
        @Mark @Single("fld") public int field;
        @Single("ctor") public Base(@Mark int x, @Single("p2") String y) { }
        @InheritedTag("method-base") @Single("m") public void method(@Mark int a, @Single("b") @Inner(id = 3) String b) { }
    }

    @InheritedTag("override")
    public static class Sub extends Base {
        public Sub() { super(0, ""); }
        @Override public void method(int a, String b) { }
    }

    @Tags({})
    public static class SubEmptyContainer extends Base {
        public SubEmptyContainer() { super(0, ""); }
    }

    @Tag("sub-single")
    public static class SubSingle extends Base {
        public SubSingle() { super(0, ""); }
    }

    @InheritedTag("iface")
    public interface Iface { }
    public static class Impl implements Iface { }

    @LocalTag("a")
    @LocalTags({ @LocalTag("b"), @LocalTag("c") })
    public static class MixedRepeat { }

    @SpecialFloats(f = Float.NaN, d = Double.POSITIVE_INFINITY)
    public static class FloatHostA { }

    @SpecialFloats(f = Float.NaN, d = Double.POSITIVE_INFINITY)
    public static class FloatHostB { }

    @SpecialFloats(f = +0.0f, d = -0.0)
    public static class ZeroPosNeg { }

    @SpecialFloats(f = -0.0f, d = +0.0)
    public static class ZeroNegPos { }

    @Rich(f = 1.5f, d = -2.5, b = (byte) 0x05, c = 'Q', t = "custom", ia = {}, ka = {})
    public static class CustomRich { }

    public static class Unannotated { }

    @Retention(RetentionPolicy.RUNTIME)
    @interface Words { String[] value(); }
    @Words({ "a|b;c:d", "", "\u00e9\ud83d\ude00\\u0041", "\ud800x\\", "\0\t'\"" })
    static class Texts { }
    interface Put<T> { void put(T t); }
    static class Box implements Put<String> { @Single("put") public void put(@Mark String s) { } }
    static class Holder { class Member { Member(@Mark int x, String y) { } } }

    public static void main(String[] args) throws Exception {
        // 1. Retention policies & basic presence
        show("sourceOnly", () -> Base.class.getAnnotation(SourceOnly.class));
        show("classOnly", () -> Base.class.getAnnotation(ClassOnly.class));
        show("mark", () -> Base.class.getAnnotation(Mark.class));
        show("single", () -> Base.class.getAnnotation(Single.class));
        show("nonAnnoClass", () -> Base.class.getAnnotation((Class) String.class));
        show("nullAnno", () -> Base.class.getAnnotation(null));
        show("isPresentNull", () -> Base.class.isAnnotationPresent(null));

        // 2. All member types & defaults & toString (JDK 17 exact format)
        Rich rich = Base.class.getAnnotation(Rich.class);
        show("richToString", rich::toString);
        show("hashCodes", () -> Base.class.getAnnotation(Single.class).hashCode() + " " + Base.class.getAnnotation(Tags.class).hashCode() + " " + rich.n().hashCode() + " " + FloatHostA.class.getAnnotation(SpecialFloats.class).hashCode());   // a class or an enum constant in it would add an identity hash
        show("sameObject", () -> (Base.class.getAnnotation(Rich.class) == rich) + " " + (Base.class.getMethod("method", int.class, String.class).getAnnotation(Single.class) == Base.class.getMethod("method", int.class, String.class).getAnnotation(Single.class)));
        show("richType", () -> rich.annotationType().getName());
        show("richValues", () -> rich.z() + " " + rich.b() + " " + rich.s() + " " + (int) rich.c() + " " + rich.i() + " " + rich.j()
            + " " + Float.floatToRawIntBits(rich.f()) + " " + Double.doubleToRawLongBits(rich.d())
            + " " + rich.k().getName() + " " + rich.e() + " " + rich.n().id() + ":" + rich.n().note());

        CustomRich_check: {
            Rich cr = CustomRich.class.getAnnotation(Rich.class);
            show("customRichToString", cr::toString);
        }

        // 3. Array cloning defensive copy
        int[] a1 = rich.ia();
        a1[0] = 999;
        int[] a2 = rich.ia();
        show("arrayClone", () -> "first=" + a1[0] + " second=" + a2[0]);

        // 4. Method.getDefaultValue() + defensive clone
        Method iaMethod = Rich.class.getMethod("ia");
        int[] d1 = (int[]) iaMethod.getDefaultValue();
        d1[0] = -1;
        int[] d2 = (int[]) iaMethod.getDefaultValue();
        show("defaultValue", () -> Arrays.toString(d2) + " noDefault=" + Single.class.getMethod("value").getDefaultValue()
            + " nonAnno=" + Base.class.getMethod("method", int.class, String.class).getDefaultValue());

        // 5. Equals & hashCode with NaN and -0.0 vs +0.0
        SpecialFloats fa = FloatHostA.class.getAnnotation(SpecialFloats.class);
        SpecialFloats fb = FloatHostB.class.getAnnotation(SpecialFloats.class);
        SpecialFloats z1 = ZeroPosNeg.class.getAnnotation(SpecialFloats.class);
        SpecialFloats z2 = ZeroNegPos.class.getAnnotation(SpecialFloats.class);
        show("floatSpecialEq", () -> "nanEq=" + fa.equals(fb) + " nanHashEq=" + (fa.hashCode() == fb.hashCode())
            + " zeroEq=" + z1.equals(z2) + " faStr=" + fa + " z2Str=" + z2);

        // 6. Manual implementation of annotation interface compared with proxy
        Mark manualMark = new Mark() {
            @Override public Class<? extends Annotation> annotationType() { return Mark.class; }
            @Override public int hashCode() { return 0; }
            @Override public boolean equals(Object o) { return o instanceof Mark; }
        };
        show("manualMarkEq", () -> Base.class.getAnnotation(Mark.class).equals(manualMark) + " hash=" + Base.class.getAnnotation(Mark.class).hashCode());

        // 7. Declared vs inherited on classes, interfaces, and methods
        show("baseDeclaredCount", () -> Base.class.getDeclaredAnnotations().length);
        show("baseAllCount", () -> Base.class.getAnnotations().length);
        show("subDeclared", () -> Arrays.toString(Sub.class.getDeclaredAnnotations()));
        show("subInheritedTag", () -> Sub.class.getAnnotation(InheritedTag.class));
        show("subNonInheritedTag", () -> Sub.class.getAnnotation(NonInheritedTag.class));
        show("subAllTypes", () -> {
            List<String> names = new ArrayList<>();
            for (Annotation a : Sub.class.getAnnotations()) names.add(a.annotationType().getSimpleName());
            return names;
        });
        show("ifaceNotInherited", () -> Impl.class.getAnnotation(InheritedTag.class));
        Method subM = Sub.class.getMethod("method", int.class, String.class);
        show("methodNotInherited", () -> subM.getAnnotation(InheritedTag.class) + " / " + Arrays.toString(subM.getAnnotations()));

        // 8. Repeatable annotations
        show("baseTags", () -> Arrays.toString(Base.class.getAnnotationsByType(Tag.class)));
        show("baseTagsContainer", () -> Base.class.getAnnotation(Tags.class));
        show("baseDirectTag", () -> Base.class.getAnnotation(Tag.class));
        show("subTagsInherited", () -> Arrays.toString(Sub.class.getAnnotationsByType(Tag.class)));
        show("subTagsDeclared", () -> Arrays.toString(Sub.class.getDeclaredAnnotationsByType(Tag.class)));
        show("subEmptyContainer", () -> "byType=" + Arrays.toString(SubEmptyContainer.class.getAnnotationsByType(Tag.class))
            + " container=" + SubEmptyContainer.class.getAnnotation(Tags.class));
        show("subSingleOverrides", () -> Arrays.toString(SubSingle.class.getAnnotationsByType(Tag.class)));
        show("mixedRepeat", () -> Arrays.toString(MixedRepeat.class.getAnnotationsByType(LocalTag.class)));
        show("unannotated", () -> Arrays.toString(Unannotated.class.getAnnotations()) + " " + Arrays.toString(Unannotated.class.getAnnotationsByType(Tag.class)));

        // 9. Field, method, constructor, and parameter annotations
        Field f = Base.class.getField("field");
        show("fieldAnnos", () -> Arrays.toString(f.getAnnotations()) + " single=" + f.getAnnotation(Single.class).value());
        Method m = Base.class.getMethod("method", int.class, String.class);
        show("methodAnnos", () -> Arrays.toString(m.getAnnotations()) + " params=" + Arrays.deepToString(m.getParameterAnnotations()));
        Constructor<?> ctor = Base.class.getConstructor(int.class, String.class);
        show("ctorAnnos", () -> Arrays.toString(ctor.getAnnotations()) + " params=" + Arrays.deepToString(ctor.getParameterAnnotations()));
        show("unannoParams", () -> Arrays.deepToString(subM.getParameterAnnotations()));

        // 10. Annotation meta-annotations on annotation interface itself
        show("tagMeta", () -> "retained=" + Tag.class.getAnnotation(Retention.class).value()
            + " inherited=" + Tag.class.isAnnotationPresent(Inherited.class)
            + " repeatable=" + Tag.class.getAnnotation(Repeatable.class).value().getSimpleName());

        // 11. Texts that need care, elements seen through an interface, nested and generic owners
        show("texts", () -> Texts.class.getAnnotation(Words.class));
        show("textsValue", () -> { StringBuilder b = new StringBuilder(); for (String w : Texts.class.getAnnotation(Words.class).value()) for (char c : w.toCharArray()) b.append((int) c).append(' '); return b; });
        AnnotatedElement[] all = { Base.class, f, m, ctor, subM, int.class, Object.class, Tag[].class };
        for (AnnotatedElement e : all) show("element", () -> e.isAnnotationPresent(Single.class) + " " + e.getAnnotation(Single.class) + " " + e.getDeclaredAnnotation(Mark.class) + " " + e.getAnnotationsByType(Mark.class).length + " " + e.getDeclaredAnnotationsByType(Tag.class).length + " " + e.getAnnotations().length + " " + e.getDeclaredAnnotations().length);
        show("bridge", () -> { int n = 0; for (Method x : Box.class.getDeclaredMethods()) if (x.getName().equals("put") && x.isAnnotationPresent(Single.class) && x.getParameterAnnotations()[0].length == 1) n++; return n; });
        show("memberCtor", () -> Arrays.deepToString(Holder.Member.class.getDeclaredConstructors()[0].getParameterAnnotations()));
        show("missing", () -> Arrays.toString(Iface.class.getAnnotations()) + Arrays.toString(FunctionalInterface.class.getAnnotationsByType(Tag.class)) + Runnable.class.isAnnotationPresent(FunctionalInterface.class));
        show("invoke", () -> Single.class.getMethod("value").invoke(Base.class.getAnnotation(Single.class)) + " " + Base.class.getAnnotation(Mark.class).equals(Base.class.getAnnotation(Mark.class)) + " " + Base.class.getAnnotation(Mark.class).equals("x"));
    }
}
