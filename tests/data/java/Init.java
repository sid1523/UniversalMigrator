import java.util.*;

public class Init {
    static StringBuilder log = new StringBuilder();
    static int note(String s) { log.append(s).append(';'); System.out.println("init " + s); return s.length(); }
    static class A { static int x = B.y + 1; static { note("A" + x); } static final int K = 42; static int get() { return x; } }
    static class B { static int y = 5; static { note("B"); } }
    static class C extends B { static int z = note("Czz"); static int q; }
    static class Config { static boolean debug = false; static int level = 3; static { note("Config"); } }
    static class Never { static { note("Never"); } static final String NAME = "never"; }
    static class Boom { static int v = Integer.parseInt("x1"); }
    enum Color { RED, GREEN; static final Map<String, Color> BY = new HashMap<>(); static { for (Color c : values()) BY.put(c.name().toLowerCase(), c); note("Color"); } }
    static final Init ONE = new Init();
    static int count = 10;
    int seen;
    Init() { count++; seen = count; }
    public static void main(String[] args) {
        System.out.println("main " + count + " " + ONE.seen);
        System.out.println(A.K + Never.NAME);
        System.out.println(A.get());
        Config.debug = true;
        System.out.println(Config.debug + " " + Config.level);
        C.q = 4;
        System.out.println(C.y + " " + C.q);
        System.out.println(Color.BY.get("green") + " " + Color.valueOf("RED"));
        try { System.out.println(Boom.v); } catch (ExceptionInInitializerError e) { System.out.println("EIIE " + e.getCause()); }
        try { Color.valueOf("BLUE"); } catch (IllegalArgumentException e) { System.out.println(e.getMessage()); }
        System.out.println(log);
    }
}
