import java.util.*;

public class Main {
    enum Cell { EMPTY, WALL, PATH }

    static class Point {
        final int r, c;
        Point(int r, int c) { this.r = r; this.c = c; }
    }

    private final Cell[][] cells;
    private final int rows, cols;

    Main(String[] lines) {
        rows = lines.length;
        cols = lines[0].length();
        cells = new Cell[rows][cols];
        for (int r = 0; r < rows; r++)
            for (int c = 0; c < cols; c++)
                cells[r][c] = lines[r].charAt(c) == '#' ? Cell.WALL : Cell.EMPTY;
    }

    int shortest(Point from, Point to) {
        int[][] dist = new int[rows][cols];
        for (int[] row : dist) Arrays.fill(row, -1);
        Deque<Point> queue = new ArrayDeque<>();
        queue.add(from);
        dist[from.r][from.c] = 0;
        int[] dr = {1, -1, 0, 0}, dc = {0, 0, 1, -1};
        while (!queue.isEmpty()) {
            Point p = queue.poll();
            if (p.r == to.r && p.c == to.c) return dist[p.r][p.c];
            for (int k = 0; k < 4; k++) {
                int r = p.r + dr[k], c = p.c + dc[k];
                if (r < 0 || c < 0 || r >= rows || c >= cols) continue;
                if (cells[r][c] == Cell.WALL || dist[r][c] >= 0) continue;
                dist[r][c] = dist[p.r][p.c] + 1;
                queue.add(new Point(r, c));
            }
        }
        return -1;
    }

    public static void main(String[] args) {
        Main g = new Main(new String[]{"..#.", ".##.", "...."});
        System.out.println(g.shortest(new Point(0, 0), new Point(0, 3)));
        System.out.println(g.shortest(new Point(0, 0), new Point(0, 2)));
    }
}
