import java.lang.annotation.*;
import java.lang.reflect.*;
import java.util.*;

/** Annotations read by reflection: retention policies, @Inherited, @Repeatable,
 * element types and defaults, parameter/record/type-use annotations, equality. */
public class AnnotationsReflect {
    @Retention(RetentionPolicy.SOURCE)
    @Target({ElementType.TYPE, ElementType.METHOD})
    @interface SourceOnly { String value(); }

    @Retention(RetentionPolicy.CLASS)
    @Target({ElementType.TYPE, ElementType.METHOD})
    @interface ClassOnly { String value(); }

    @Retention(RetentionPolicy.RUNTIME)
    @Target(ElementType.TYPE)
    @Inherited
    @interface InheritedMeta { String name(); }

    @Retention(RetentionPolicy.RUNTIME)
    @Target(ElementType.TYPE)
    @interface DirectMeta { String name(); }

    @Retention(RetentionPolicy.RUNTIME)
    @Target({ElementType.TYPE, ElementType.METHOD})
    @Repeatable(Tags.class)
    @interface Tag { String value(); }

    @Retention(RetentionPolicy.RUNTIME)
    @Target({ElementType.TYPE, ElementType.METHOD})
    @interface Tags { Tag[] value(); }

    enum Level { LOW, HIGH }

    @Retention(RetentionPolicy.RUNTIME)
    @Target(ElementType.TYPE)
    @interface Inner { int code(); }

    @Retention(RetentionPolicy.RUNTIME)
    @Target({ElementType.TYPE, ElementType.METHOD, ElementType.FIELD, ElementType.CONSTRUCTOR, ElementType.PARAMETER})
    @interface Rich {
        int num() default 7;
        boolean flag() default true;
        String text() default "def";
        Class<?> type() default Void.class;
        Level level() default Level.LOW;
        Inner inner() default @Inner(code = 1);
        String[] items() default {"x", "y"};
    }

    @Retention(RetentionPolicy.RUNTIME)
    @Target(ElementType.TYPE_USE)
    @interface NonNullType {}

    @Retention(RetentionPolicy.RUNTIME)
    @Target({ElementType.RECORD_COMPONENT, ElementType.PARAMETER, ElementType.FIELD, ElementType.METHOD})
    @interface Label { String value(); }

    @InheritedMeta(name = "iface-inh")
    @DirectMeta(name = "iface-dir")
    interface MetaIface {
        @Tag("iface-m")
        void work();
    }

    @SourceOnly("src")
    @ClassOnly("cls")
    @InheritedMeta(name = "base-inh")
    @DirectMeta(name = "base-dir")
    @Tag("base-1")
    @Tag("base-2")
    @Rich(num = 42, flag = false, text = "hi", type = String.class, level = Level.HIGH, inner = @Inner(code = 9), items = {"a", "b"})
    static class Base {
        @Rich(text = "field")
        public int count;

        @Rich(num = 3)
        public Base(@Label("ctor-p") String name) {}

        @Tag("single")
        public @NonNullType String greet(@Label("p0") int x, @Rich(flag = false) @NonNullType String s) {
            return s + x;
        }
    }

    static class Sub extends Base implements MetaIface {
        public Sub(String name) { super(name); }
        @Override public void work() {}
        @Override public String greet(int x, String s) { return super.greet(x, s); }
    }

    @Rich
    static class Defaulted {}

    @Rich
    static class Defaulted2 {}

    @Rich(num = 8)
    static class DiffDefaulted {}

    record Entry(@Label("comp") String key, int value) {}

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

    static String sortedNames(Annotation[] anns) {
        List<String> names = new ArrayList<>();
        for (Annotation a : anns) {
            names.add(a.annotationType().getSimpleName());
        }
        Collections.sort(names);
        return names.toString();
    }

    static String tagValues(Tag[] tags) {
        List<String> vals = new ArrayList<>();
        for (Tag t : tags) vals.add(t.value());
        return vals.toString();
    }

    public static void main(String[] args) throws Exception {
        // Retention policies
        show("retention.source", () -> Base.class.getAnnotation(SourceOnly.class));
        show("retention.class", () -> Base.class.getAnnotation(ClassOnly.class));
        show("retention.runtime.present", () -> Base.class.getAnnotation(Rich.class) != null);
        show("retention.isAnnotation", () -> Rich.class.isAnnotation() + "," + Base.class.isAnnotation());

        // Class annotations (all vs declared) and @Inherited rules
        show("base.annotations", () -> sortedNames(Base.class.getAnnotations()));
        show("base.declared", () -> sortedNames(Base.class.getDeclaredAnnotations()));
        show("sub.annotations", () -> sortedNames(Sub.class.getAnnotations()));
        show("sub.declared", () -> sortedNames(Sub.class.getDeclaredAnnotations()));
        show("sub.inheritedFromBase", () -> Sub.class.getAnnotation(InheritedMeta.class).name());
        show("sub.directFromBase", () -> Sub.class.getAnnotation(DirectMeta.class));
        show("iface.inheritedPresent", () -> MetaIface.class.getAnnotation(InheritedMeta.class).name());

        // @Repeatable behavior
        show("base.getTag", () -> Base.class.getAnnotation(Tag.class));
        show("base.getTagsContainer", () -> tagValues(Base.class.getAnnotation(Tags.class).value()));
        show("base.getTagsByType", () -> tagValues(Base.class.getAnnotationsByType(Tag.class)));
        show("sub.getTagsByType", () -> tagValues(Sub.class.getAnnotationsByType(Tag.class)));

        Method baseGreet = Base.class.getDeclaredMethod("greet", int.class, String.class);
        Method subGreet = Sub.class.getDeclaredMethod("greet", int.class, String.class);
        show("baseGreet.getTag", () -> baseGreet.getAnnotation(Tag.class).value());
        show("baseGreet.getTagsContainer", () -> baseGreet.getAnnotation(Tags.class));
        show("baseGreet.getTagsByType", () -> tagValues(baseGreet.getAnnotationsByType(Tag.class)));
        show("subGreet.annotations", () -> sortedNames(subGreet.getAnnotations()));

        // Rich element values and defaults
        Rich r = Base.class.getAnnotation(Rich.class);
        show("rich.values", () -> r.num() + "|" + r.flag() + "|" + r.text() + "|" + r.type().getSimpleName()
            + "|" + r.level() + "|" + r.inner().code() + "|" + Arrays.toString(r.items()));
        Rich d = Defaulted.class.getAnnotation(Rich.class);
        show("rich.defaults", () -> d.num() + "|" + d.flag() + "|" + d.text() + "|" + d.type().getSimpleName()
            + "|" + d.level() + "|" + d.inner().code() + "|" + Arrays.toString(d.items()));
        show("rich.methodDefault", () -> Rich.class.getDeclaredMethod("num").getDefaultValue());
        show("rich.requiredDefault", () -> Label.class.getDeclaredMethod("value").getDefaultValue());

        // Annotation equality and reflective invocation
        Rich d2 = Defaulted2.class.getAnnotation(Rich.class);
        Rich diff = DiffDefaulted.class.getAnnotation(Rich.class);
        show("rich.equality", () -> "same=" + d.equals(d2) + "|diff=" + d.equals(diff)
            + "|hashEq=" + (d.hashCode() == d2.hashCode()) + "|type=" + d.annotationType().getSimpleName());
        show("rich.invoke", () -> Rich.class.getDeclaredMethod("text").invoke(r));

        // Field, constructor, parameter, and type-use annotations
        Field f = Base.class.getDeclaredField("count");
        show("field.richText", () -> f.getAnnotation(Rich.class).text());
        Constructor<Base> ctor = Base.class.getDeclaredConstructor(String.class);
        show("ctor.richNum", () -> ctor.getAnnotation(Rich.class).num());
        show("ctor.param0", () -> sortedNames(ctor.getParameterAnnotations()[0]));
        Annotation[][] paramAnns = baseGreet.getParameterAnnotations();
        show("method.param0", () -> sortedNames(paramAnns[0]));
        show("method.param1", () -> sortedNames(paramAnns[1]));
        show("method.typeUse.ret", () -> sortedNames(baseGreet.getAnnotatedReturnType().getAnnotations()));
        show("method.typeUse.p1", () -> sortedNames(baseGreet.getAnnotatedParameterTypes()[1].getAnnotations()));

        // Record component target propagation
        RecordComponent rc = Entry.class.getRecordComponents()[0];
        show("record.component", () -> rc.getName() + ":" + sortedNames(rc.getAnnotations()));
        show("record.field", () -> sortedNames(Entry.class.getDeclaredField("key").getAnnotations()));
        show("record.accessor", () -> sortedNames(Entry.class.getDeclaredMethod("key").getAnnotations()));
        show("record.ctorParam0", () -> sortedNames(Entry.class.getDeclaredConstructor(String.class, int.class).getParameterAnnotations()[0]));

        // Error case
        show("getAnnotation.null", () -> Base.class.getAnnotation(null));
    }
}
