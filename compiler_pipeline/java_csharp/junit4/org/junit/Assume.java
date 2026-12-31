package org.junit;
public class Assume {
    public static void assumeTrue(boolean c) { if (!c) throw new org.opentest4j.TestAbortedException("assumption failed"); }
    public static void assumeTrue(String m, boolean c) { assumeTrue(c); }
    public static void assumeFalse(boolean c) { assumeTrue(!c); }
    public static void assumeNotNull(Object... all) { for (Object x : all) assumeTrue(x != null); }
}
