import java.util.*;

public class Graph {
    private final int n; private final List<List<int[]>> adj = new ArrayList<>();
    Graph(int n) { this.n = n; for (int i = 0; i < n; i++) adj.add(new ArrayList<>()); }
    void edge(int a, int b, int w) { adj.get(a).add(new int[]{b, w}); adj.get(b).add(new int[]{a, w}); }
    long[] dijkstra(int s) {
        long[] dist = new long[n]; Arrays.fill(dist, Long.MAX_VALUE); dist[s] = 0;
        PriorityQueue<long[]> q = new PriorityQueue<>(Comparator.comparingLong(x -> x[0])); q.add(new long[]{0, s});
        while (!q.isEmpty()) { long[] c = q.remove(); int u = (int) c[1]; if (c[0] > dist[u]) continue; for (int[] e : adj.get(u)) { long nd = c[0] + e[1]; if (nd < dist[e[0]]) { dist[e[0]] = nd; q.add(new long[]{nd, e[0]}); } } }
        return dist;
    }
    List<Integer> bfs(int s) { boolean[] vis = new boolean[n]; List<Integer> out = new ArrayList<>(); Queue<Integer> q = new LinkedList<>(); q.offer(s); vis[s] = true; while (q.peek() != null) { int u = q.poll(); out.add(u); for (int[] e : adj.get(u)) if (!vis[e[0]]) { vis[e[0]] = true; q.offer(e[0]); } } return out; }
    static class DSU { int[] p, sz; DSU(int n) { p = new int[n]; sz = new int[n]; for (int i = 0; i < n; i++) { p[i] = i; sz[i] = 1; } } int find(int x) { return p[x] == x ? x : (p[x] = find(p[x])); } boolean union(int a, int b) { a = find(a); b = find(b); if (a == b) return false; if (sz[a] < sz[b]) { int t = a; a = b; b = t; } p[b] = a; sz[a] += sz[b]; return true; } }
    static int[][] matmul(int[][] a, int[][] b) { int n = a.length, m = b[0].length; int[][] c = new int[n][m]; for (int i = 0; i < n; i++) for (int j = 0; j < m; j++) for (int k = 0; k < b.length; k++) c[i][j] += a[i][k] * b[k][j]; return c; }
    static String lcs(String a, String b) { int[][] d = new int[a.length() + 1][b.length() + 1]; for (int i = a.length() - 1; i >= 0; i--) for (int j = b.length() - 1; j >= 0; j--) d[i][j] = a.charAt(i) == b.charAt(j) ? 1 + d[i + 1][j + 1] : Math.max(d[i + 1][j], d[i][j + 1]); StringBuilder sb = new StringBuilder(); int i = 0, j = 0; while (i < a.length() && j < b.length()) { if (a.charAt(i) == b.charAt(j)) { sb.append(a.charAt(i)); i++; j++; } else if (d[i + 1][j] >= d[i][j + 1]) i++; else j++; } return sb.toString(); }
    static void permute(int[] a, int k, List<String> out) { if (k == a.length) { out.add(Arrays.toString(a)); return; } for (int i = k; i < a.length; i++) { int t = a[k]; a[k] = a[i]; a[i] = t; permute(a, k + 1, out); t = a[k]; a[k] = a[i]; a[i] = t; } }
    static int queens(int n, int r, int c, int d1, int d2) { if (r == n) return 1; int s = 0; for (int free = ~(c | d1 | d2) & ((1 << n) - 1); free != 0; free &= free - 1) { int b = free & -free; s += queens(n, r + 1, c | b, (d1 | b) << 1, (d2 | b) >>> 1); } return s; }
    static int hash(byte[] d) { int h = 0x811c9dc5; for (byte x : d) { h ^= x & 0xff; h *= 16777619; } return h; }
    static long lcg(long s) { return (s * 0x5DEECE66DL + 0xBL) & ((1L << 48) - 1); }
    static void quick(int[] a, int l, int h) { if (l >= h) return; int p = a[(l + h) >>> 1], i = l, j = h; while (i <= j) { while (a[i] < p) i++; while (a[j] > p) j--; if (i <= j) { int t = a[i]; a[i++] = a[j]; a[j--] = t; } } quick(a, l, j); quick(a, i, h); }
    public static void main(String[] args) {
        Graph g = new Graph(6); int[][] es = {{0, 1, 7}, {0, 2, 9}, {0, 5, 14}, {1, 2, 10}, {1, 3, 15}, {2, 3, 11}, {2, 5, 2}, {3, 4, 6}}; for (int[] e : es) g.edge(e[0], e[1], e[2]);
        System.out.println(Arrays.toString(g.dijkstra(0)) + " " + g.bfs(0));
        DSU d = new DSU(6); Arrays.sort(es, (x, y) -> x[2] - y[2]); int w = 0; for (int[] e : es) if (d.union(e[0], e[1])) w += e[2]; System.out.println(w);
        System.out.println(Arrays.deepToString(matmul(new int[][]{{1, 2}, {3, 4}}, new int[][]{{0, 1}, {1, 0}})) + " " + lcs("AGGTABQXY", "GXTXAYBQ"));
        List<String> ps = new ArrayList<>(); permute(new int[]{1, 2, 3}, 0, ps); System.out.println(ps + " " + queens(8, 0, 0, 0, 0));
        System.out.println(hash("hello world".getBytes()) + " " + lcg(42) + " " + lcg(lcg(1L << 47)));
        int[] a = new int[200]; long s = 7; for (int i = 0; i < a.length; i++) { s = lcg(s); a[i] = (int) (s >>> 16); } quick(a, 0, a.length - 1); boolean ok = true; for (int i = 1; i < a.length; i++) ok &= a[i - 1] <= a[i]; System.out.println(ok + " " + a[0] + " " + a[199] + " " + Arrays.hashCode(a) + " " + Arrays.binarySearch(a, a[57]));
        boolean[] comp = new boolean[100]; int cnt = 0; for (int i = 2; i < 100; i++) { if (comp[i]) continue; cnt++; for (int j = i * i; j < 100; j += i) comp[j] = true; } System.out.println(cnt);
        int[] src = {1, 2, 3, 4, 5}; System.arraycopy(src, 0, src, 1, 4); System.out.println(Arrays.toString(src) + Arrays.toString(Arrays.copyOfRange(src, 3, 7)) + Arrays.equals(src, src.clone()) + (src == src.clone()) + Arrays.stream(src).sum() + Arrays.asList(1, 2).hashCode());
        long[][] jag = new long[3][]; jag[1] = new long[]{1L << 40}; System.out.println(jag[0] == null ? "null " + jag[1][0] : "x"); char[][] grid = new char[2][3]; for (char[] r : grid) Arrays.fill(r, '.'); grid[1][2] = '#'; for (char[] r : grid) System.out.println(new String(r)); 
    }
}
