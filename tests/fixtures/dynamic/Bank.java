import java.util.*;
import java.util.function.*;
import java.util.stream.*;

public class Bank {
    static class InsufficientFunds extends RuntimeException { InsufficientFunds(String id, long need) { super(id + " needs " + need); } }
    sealed interface Event permits Deposit, Withdraw {} record Deposit(String id, long cents) implements Event {} record Withdraw(String id, long cents) implements Event {}
    private final Map<String, Long> accounts = new TreeMap<>(); private final Deque<Event> log = new ArrayDeque<>();
    void apply(Event e) { log.push(e); if (e instanceof Deposit d) accounts.merge(d.id(), d.cents(), Long::sum); else if (e instanceof Withdraw w) { long have = accounts.getOrDefault(w.id(), 0L); if (have < w.cents()) throw new InsufficientFunds(w.id(), w.cents() - have); accounts.put(w.id(), have - w.cents()); } }
    static int[][] matmul(int[][] a, int[][] b) { int n = a.length; int[][] c = new int[n][n]; for (int i = 0; i < n; i++) for (int j = 0; j < n; j++) for (int k = 0; k < n; k++) c[i][j] += a[i][k] * b[k][j]; return c; }
    static List<Integer> primes(int n) { boolean[] comp = new boolean[n + 1]; List<Integer> r = new ArrayList<>(); for (int i = 2; i <= n; i++) { if (comp[i]) continue; r.add(i); for (long j = (long) i * i; j <= n; j += i) comp[(int) j] = true; } return r; }
    static long hash(String s) { long h = 0xcbf29ce484222325L; for (byte b : s.getBytes()) { h ^= b & 0xff; h *= 0x100000001b3L; } return h; }
    static class Graph { final Map<Integer, List<Integer>> adj = new HashMap<>(); void edge(int a, int b) { adj.computeIfAbsent(a, k -> new ArrayList<>()).add(b); adj.computeIfAbsent(b, k -> new ArrayList<>()).add(a); }
        List<Integer> bfs(int s) { Set<Integer> seen = new HashSet<>(); Queue<Integer> q = new LinkedList<>(); List<Integer> out = new ArrayList<>(); q.add(s); seen.add(s); while (!q.isEmpty()) { int u = q.remove(); out.add(u); for (int v : adj.get(u)) if (seen.add(v)) q.offer(v); } return out; } }
    static class Matrix<T extends Number> { double total; void add(T t) { total += t.doubleValue(); } }
    interface Greeter { String greet(String n); default Greeter twice() { return n -> greet(greet(n)); } static Greeter of(String p) { return n -> p + n; } }
    static String roman(int n) { int[] v = {1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1}; String[] s = {"M", "CM", "D", "CD", "C", "XC", "L", "XL", "X", "IX", "V", "IV", "I"}; StringBuilder b = new StringBuilder(); for (int i = 0; i < v.length; i++) while (n >= v[i]) { b.append(s[i]); n -= v[i]; } return b.toString(); }
    static <T> void permute(List<T> l, int k, Consumer<List<T>> f) { if (k == l.size()) { f.accept(new ArrayList<>(l)); return; } for (int i = k; i < l.size(); i++) { Collections.swap(l, k, i); permute(l, k + 1, f); Collections.swap(l, k, i); } }
    enum Planet { EARTH(5.976e+24, 6.37814e6), MARS(6.421e+23, 3.3972e6); final double mass, radius; Planet(double m, double r) { mass = m; radius = r; } double g() { return 6.67300E-11 * mass / (radius * radius); } }
    public static void main(String[] args) {
        Bank b = new Bank(); b.apply(new Deposit("ann", 5_000)); b.apply(new Withdraw("ann", 1_250)); b.apply(new Deposit("bob", 1)); try { b.apply(new Withdraw("bob", 100)); } catch (InsufficientFunds e) { System.out.println(e); } System.out.println(b.accounts + " " + b.log.peek() + " " + b.log.size());
        System.out.println(Arrays.deepToString(matmul(new int[][]{{1, 2}, {3, 4}}, new int[][]{{5, 6}, {7, 8}})) + primes(50) + hash("hello") + " " + Long.toHexString(hash("wörld")));
        Graph g = new Graph(); int[][] es = {{1, 2}, {1, 3}, {2, 4}, {3, 4}, {4, 5}}; for (int[] e : es) g.edge(e[0], e[1]); System.out.println(g.bfs(1) + " " + g.adj); Matrix<Integer> m = new Matrix<>(); m.add(3); m.add(4); System.out.println(m.total); System.out.println(Greeter.of("hi ").twice().greet("x") + " " + roman(1994));
        List<String> ps = new ArrayList<>(); permute(new ArrayList<>(List.of('a', 'b', 'c')), 0, l -> ps.add(l.stream().map(String::valueOf).collect(Collectors.joining()))); System.out.println(ps); for (Planet p : Planet.values()) System.out.printf("%s %.3f %s%n", p, p.g(), p.g()); EnumMap<Planet, String> em = new EnumMap<>(Planet.class); em.put(Planet.MARS, "red"); em.put(Planet.EARTH, "blue"); System.out.println(em);
        System.out.println(Stream.iterate(1, x -> x * 2).limit(10).map(String::valueOf).collect(Collectors.joining(" ")) + " " + IntStream.of(3, 1, 2).boxed().sorted(Collections.reverseOrder()).toList() + " " + Stream.of(List.of(1, 2), List.of(3)).flatMap(List::stream).reduce(0, Integer::sum) + " " + DoubleStream.of(1, 2, 4).average().orElse(0));
        String txt = "It was the best of times, it was the worst of times"; Map<String, Long> wc = Arrays.stream(txt.toLowerCase().split("\\W+")).collect(Collectors.groupingBy(Function.identity(), Collectors.counting())); wc.entrySet().stream().sorted(Map.Entry.<String, Long>comparingByValue().reversed().thenComparing(Map.Entry.comparingByKey())).limit(3).forEach(e -> System.out.println(e.getKey() + " " + e.getValue())); System.out.println(wc);
        long seed = 12345; for (int i = 0; i < 5; i++) { seed = seed * 6364136223846793005L + 1442695040888963407L; System.out.print((seed >>> 33) % 100 + " "); } System.out.println(); int h = 17; for (char c : "overflow".toCharArray()) h = h * 31 + c; System.out.println(h + " " + (h >>> 5) + " " + (byte) h + " " + (h ^ h << 7) + " " + Integer.toHexString(h) + " " + Integer.reverse(h) + " " + Integer.rotateLeft(h, 5));
        try { Iterator<String> it = List.<String>of().iterator(); it.next(); } catch (NoSuchElementException e) { System.out.println("nse"); } try { "abc".substring(5); } catch (StringIndexOutOfBoundsException e) { System.out.println(e.getMessage()); } try { new ArrayList<>(List.of(1)).get(3); } catch (IndexOutOfBoundsException e) { System.out.println(e.getMessage()); } System.exit(3);
    }
}
