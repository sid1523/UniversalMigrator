import java.util.*;
public class Life {
    private final boolean[][] g; private final int w, h; private static final int[][] D = {{-1, -1}, {-1, 0}, {-1, 1}, {0, -1}, {0, 1}, {1, -1}, {1, 0}, {1, 1}};
    Life(String... rows) { h = rows.length; w = rows[0].length(); g = new boolean[h][w]; for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) g[y][x] = rows[y].charAt(x) == '#'; }
    private Life(boolean[][] g) { this.g = g; h = g.length; w = g[0].length; }
    Life step() { boolean[][] n = new boolean[h][w]; for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) { int c = 0; for (int[] d : D) { int yy = (y + d[0] + h) % h, xx = (x + d[1] + w) % w; if (g[yy][xx]) c++; } n[y][x] = c == 3 || g[y][x] && c == 2; } return new Life(n); }
    @Override public String toString() { StringBuilder sb = new StringBuilder(); for (boolean[] r : g) { for (boolean b : r) sb.append(b ? '#' : '.'); sb.append('\n'); } return sb.toString(); }
    @Override public int hashCode() { return Arrays.deepHashCode(g); } @Override public boolean equals(Object o) { return o instanceof Life && Arrays.deepEquals(g, ((Life) o).g); }
    public static void main(String[] a) { Life l = new Life(".#......", "..#.....", "###.....", "........", "........", "........"); Set<Life> seen = new HashSet<>(); int k = 0; while (seen.add(l)) { l = l.step(); k++; } System.out.print(l); System.out.println(k + " " + l.hashCode()); }
}
