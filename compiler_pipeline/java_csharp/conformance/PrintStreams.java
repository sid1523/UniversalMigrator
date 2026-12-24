import java.io.*; import java.nio.charset.*; import java.util.*;
/** PrintStream: its character set, its flushing, and subclasses that watch what is printed. */
public class PrintStreams {
    static class Log extends ByteArrayOutputStream { final StringBuilder calls = new StringBuilder(); @Override public void write(int b) { calls.append("w1 "); super.write(b); } @Override public void write(byte[] b, int o, int n) { calls.append("w").append(n).append("n "); super.write(b, o, n); } @Override public void flush() { calls.append("f "); } @Override public void close() { calls.append("c "); } }
    static class Tee extends PrintStream { final StringBuilder seen = new StringBuilder(); Tee(OutputStream o) { super(o, true); } @Override public void write(byte[] b, int o, int n) { seen.append("[" + n + "]"); super.write(b, o, n); } @Override public void write(int b) { seen.append("(" + b + ")"); super.write(b); } }
    static class Loud extends PrintStream { Loud(OutputStream o) { super(o); } @Override public void print(String s) { super.print(s == null ? "NULL" : s.toUpperCase()); } @Override public void print(int i) { super.print("#" + i); } @Override public void print(char c) { super.print("'" + c); } }
    static class Bad extends OutputStream { public void write(int b) throws IOException { throw new IOException("no"); } }
    interface Run { Object run() throws Exception; }
    static void t(String n, Run r) { String s; try { s = String.valueOf(r.run()); } catch (Exception e) { s = e.toString(); } System.out.println(n + " " + s); }
    static void use(PrintStream p) throws IOException { p.print("a\u00e9"); p.print("x\n"); p.println(7); p.println('c'); p.print(1.5); p.println((Object) null); p.append("seq").append('d').append("abcd", 1, 3); p.printf("%d%s", 4, "z"); p.println(new char[] {'h', 'i'}); p.write(65); p.write(10); p.write(new byte[] {66, 67}); p.println(true); p.println(2L); p.print("\ud83d"); p.print("\ude00"); }
    public static void main(String[] args) throws Exception {
        for (String cs : new String[] {"UTF-8", "windows-1252", "UTF-16", "UTF-16LE", "IBM037"}) for (boolean auto : new boolean[] {false, true}) { Log l = new Log(); PrintStream p = new PrintStream(l, auto, cs); use(p); p.print("\ud83d"); p.close(); p.close(); p.print("late"); System.out.println(cs + auto + Arrays.toString(l.toByteArray()) + l.calls + p.checkError()); }
        Log l = new Log(); Tee tee = new Tee(l); use(tee); System.out.println(tee.seen + l.toString("UTF-8")); l = new Log(); use(new Loud(l)); System.out.println(l.toString("UTF-8"));
        t("bad", () -> { PrintStream p = new PrintStream(new Bad()); p.print("x"); return p.checkError() + " " + new PrintStream(p).checkError(); });
        t("none", () -> new PrintStream(new Bad(), true, "nope")); t("odd", () -> new PrintStream(new Bad(), true, "-")); t("null", () -> new PrintStream(new Bad(), true, (String) null)); t("null stream", () -> new PrintStream((OutputStream) null));
        Log m = new Log(); PrintStream s = new PrintStream(m, false, StandardCharsets.ISO_8859_1); s.print("\u00e9\u20ac"); s.flush(); System.out.println(Arrays.toString(m.toByteArray()));
        for (String cs : new String[] {"UTF-8", "UTF-16", "windows-1252"}) { Log g = new Log(); PrintStream q = new PrintStream(g, true, cs); q.print("a\u00e9\u20ac\ud83d\ude00".repeat(3000)); q.println("x".repeat(8192)); q.print("y".repeat(1999) + "\n"); System.out.println("long text " + cs + " " + g.size() + " " + Arrays.hashCode(g.toByteArray()) + " " + g.calls); }
        System.out.format(Locale.ROOT, "%.2f|%5d%n", 1.5, 3).printf(Locale.ROOT, "%s%n", "end");
        PrintStream before = System.out; Log c = new Log(); System.setOut(new Tee(c)); System.out.println("caught"); System.out.flush(); System.setOut(before); System.out.println(c.toString("UTF-8").trim());
    }
}
