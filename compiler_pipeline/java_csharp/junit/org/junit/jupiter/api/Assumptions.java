package org.junit.jupiter.api;
import java.util.function.*;
public class Assumptions {
    public static void assumeTrue(boolean c) { assumeTrue(c, ""); } public static void assumeTrue(boolean c, String m) { if (!c) throw new org.opentest4j.TestAbortedException(m); } public static void assumeTrue(BooleanSupplier c) { assumeTrue(c.getAsBoolean()); }
    public static <T> T abort() { return abort(""); } public static <T> T abort(String m) { throw new org.opentest4j.TestAbortedException(m); } public static <T> T abort(Supplier<String> m) { return abort(m.get()); }
    public static void assumeFalse(boolean c) { assumeTrue(!c); } public static void assumeFalse(boolean c, String m) { assumeTrue(!c, m); }
    public static void assumeTrue(boolean c, Supplier<String> m) { if (!c) throw new org.opentest4j.TestAbortedException(m.get()); } public static void assumeFalse(boolean c, Supplier<String> m) { assumeTrue(!c, m); } public static void assumeFalse(BooleanSupplier c) { assumeTrue(!c.getAsBoolean()); }
}
