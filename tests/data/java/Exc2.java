import java.util.*;

public class Exc2 {
    static class AppEx extends RuntimeException { final int code; AppEx(String m, int code) { super(m); this.code = code; } AppEx(Throwable t) { super(t); code = -1; } }
    static class SubEx extends AppEx { SubEx() { super("sub", 9); } @Override public String getMessage() { return "[" + super.getMessage() + "]"; } }
    static class Res implements AutoCloseable { final String n; Res(String n) { this.n = n; System.out.println("open " + n); if (n.equals("bad")) throw new IllegalStateException("no " + n); } public void close() { System.out.println("close " + n); if (n.startsWith("x")) throw new AppEx("close " + n, 1); } }
    static int f(int n) { try { if (n == 0) throw new AppEx("zero", 0); if (n == 1) return 10 / (n - 1); return n; } catch (ArithmeticException e) { System.out.println(e.getMessage()); return -1; } finally { System.out.println("fin " + n); if (n == 7) return 70; } }
    static void deep(int n) { if (n == 0) throw new UnsupportedOperationException(); deep(n - 1); }
    public static void main(String[] args) {
        System.out.println(f(1) + " " + f(2) + " " + f(7));
        try { f(0); } catch (AppEx e) { System.out.println(e + " " + e.code); }
        try (Res a = new Res("a"); Res b = new Res("xb")) { System.out.println("body"); throw new RuntimeException("body"); }
        catch (RuntimeException e) { System.out.println(e.getMessage() + " " + e.getSuppressed().length + " " + e.getSuppressed()[0]); } finally { System.out.println("done"); }
        try (Res a = new Res("a"); Res b = new Res("bad")) { System.out.println("never"); } catch (IllegalStateException e) { System.out.println(e); }
        try (Res a = new Res("x1")) { System.out.println("ok"); } catch (AppEx e) { System.out.println(e.getMessage()); }
        try { throw new SubEx(); } catch (AppEx e) { System.out.println(e + " " + e.getMessage() + " " + (e instanceof SubEx)); }
        try { try { deep(3); } catch (UnsupportedOperationException e) { throw new AppEx(e); } } catch (AppEx e) { System.out.println(e.getMessage() + " | " + e.getCause()); }
        int[] a = new int[3];
        Object[] tests = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12};
        for (Object t : tests) {
            try {
                switch ((Integer) t) {
                    case 0: a[3] = 1; break;
                    case 1: a[-1]++; break;
                    case 2: "abc".charAt(5); break;
                    case 3: "abc".substring(2, 1); break;
                    case 4: Integer.parseInt("12x"); break;
                    case 5: new ArrayList<>(List.of(1, 2)).get(2); break;
                    case 6: Object o = null; o.toString(); break;
                    case 7: new ArrayDeque<Integer>().pop(); break;
                    case 8: int[] neg = new int[-2]; break;
                    case 9: List.of(1).iterator().remove(); break;
                    case 10: throw new Error("custom");
                    case 11: Objects.requireNonNull(null, "must"); break;
                    default: Integer n = null; int z = n; 
                }
                System.out.println("none " + t);
            } catch (IndexOutOfBoundsException | NumberFormatException e) { System.out.println(t + " " + e); }
            catch (NullPointerException e) { System.out.println(t + " NPE"); }
            catch (RuntimeException e) { System.out.println(t + " R " + e); }
            catch (Throwable e) { System.out.println(t + " T " + e); }
        }
        String s = null; System.out.println("x" + s + null + 'c' + 1 + 2L + 3.0f + 4.0 + true + new int[0].length);
        throw new AppEx("end", 3);
    }
}
