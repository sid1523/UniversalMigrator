import java.lang.annotation.*;
import java.lang.reflect.*;
import java.util.*;

/** Annotations on enum constants, records, inner and anonymous classes and annotation types. */
public class AnnotationPlaces {
    @Retention(RetentionPolicy.RUNTIME) @interface Note { String value() default "d"; }
    enum Shade { @Note("dark") DARK, @Deprecated LIGHT; final int depth = 2; Shade() { } }
    @Deprecated(since = "3", forRemoval = true) static class Old { @Deprecated void gone() { } }
    static class Plain { @Note Plain() { } @Note("f") int field; }
    record Pair(@Note("a") int a, String b) { }
    @Note class Inner { Inner(@Note("p") int x) { } }
    static void run(int i) throws Exception {
        switch (i) {
            case 0 -> System.out.println(Shade.class.getField("DARK").getAnnotation(Note.class) + " " + Arrays.toString(Shade.class.getField("LIGHT").getAnnotations()));
            case 11 -> { for (Field f : Shade.class.getDeclaredFields()) System.out.println(f.getName() + " " + f.getModifiers() + " " + f.isEnumConstant() + f.isSynthetic()); for (Shade x : Shade.values()) { Note n = Shade.class.getField(x.name()).getAnnotation(Note.class); System.out.println(x + " " + (n == null ? "-" : n.value())); } }
            case 1 -> System.out.println(Old.class.getAnnotation(Deprecated.class) + " " + Old.class.getDeclaredMethod("gone").getAnnotation(Deprecated.class));
            case 2 -> System.out.println(Plain.class.getDeclaredConstructor().isAnnotationPresent(Note.class) + " " + Plain.class.getDeclaredField("field").isAnnotationPresent(Note.class));
            case 3 -> System.out.println(Arrays.deepToString(Pair.class.getDeclaredConstructors()[0].getParameterAnnotations()) + Arrays.toString(Pair.class.getDeclaredMethod("a").getAnnotations()));
            case 5 -> System.out.println(Arrays.toString(Runnable.class.getAnnotations()) + " " + Arrays.toString(Object.class.getAnnotations()));
            case 6 -> { Object o = new Object() { @Note("local") int v; }; System.out.println(o.getClass().getDeclaredFields()[0].getAnnotation(Note.class)); }
            case 7 -> System.out.println(Arrays.toString(Note.class.getAnnotations()) + " " + Arrays.toString(Retention.class.getAnnotations()));
            case 9 -> System.out.println(Arrays.deepToString(Inner.class.getDeclaredConstructors()[0].getParameterAnnotations()) + " " + Inner.class.getAnnotation(Note.class).getClass().isInterface() + Proxy.isProxyClass(Inner.class.getAnnotation(Note.class).getClass()));
            case 10 -> { int n = 0; for (Class<?> c : new Class<?>[] {Old.class, Plain.class, Inner.class, Pair.class}) for (Annotation a : c.getAnnotations()) n += a.annotationType().getDeclaredMethods().length; System.out.println(n); }
        }
    }
    public static void main(String[] args) throws Exception { for (int i = 0; i <= 11; i++) run(i); }
}
