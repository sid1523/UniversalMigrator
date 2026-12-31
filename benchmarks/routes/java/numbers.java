import java.util.ArrayList;
import java.util.List;

public class Main {
    static List<Integer> primes(int limit) {
        boolean[] composite = new boolean[limit + 1];
        List<Integer> found = new ArrayList<>();
        for (int n = 2; n <= limit; n++) {
            if (!composite[n]) {
                found.add(n);
                for (int m = n * n; m <= limit; m += n) {
                    composite[m] = true;
                }
            }
        }
        return found;
    }

    static int gcd(int a, int b) {
        return b == 0 ? a : gcd(b, a % b);
    }

    static int[][] multiply(int[][] a, int[][] b) {
        int[][] out = new int[a.length][b[0].length];
        for (int i = 0; i < a.length; i++) {
            for (int j = 0; j < b[0].length; j++) {
                for (int k = 0; k < b.length; k++) {
                    out[i][j] += a[i][k] * b[k][j];
                }
            }
        }
        return out;
    }

    public static void main(String[] args) {
        System.out.println(primes(40));
        System.out.println(gcd(84, 36) + " " + (-7 / 2) + " " + (-7 % 3));
        int hash = 17;
        for (int i = 0; i < 10; i++) {
            hash = hash * 31 + i;
        }
        System.out.println(hash);
        for (int[] row : multiply(new int[][] {{1, 2}, {3, 4}}, new int[][] {{5, 6}, {7, 8}})) {
            System.out.println(row[0] + " " + row[1]);
        }
    }
}
