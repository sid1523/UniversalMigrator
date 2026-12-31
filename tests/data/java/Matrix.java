import java.util.*;
import java.util.stream.*;
public class Matrix {
    private final double[][] d; Matrix(double[][] d) { this.d = d; }
    static Matrix id(int n) { double[][] r = new double[n][n]; for (int i = 0; i < n; i++) r[i][i] = 1; return new Matrix(r); }
    double det() { int n = d.length; double[][] m = new double[n][]; for (int i = 0; i < n; i++) m[i] = d[i].clone(); double det = 1; for (int c = 0; c < n; c++) { int p = c; for (int r = c + 1; r < n; r++) if (Math.abs(m[r][c]) > Math.abs(m[p][c])) p = r; if (m[p][c] == 0) return 0; if (p != c) { double[] t = m[p]; m[p] = m[c]; m[c] = t; det = -det; } det *= m[c][c]; for (int r = c + 1; r < n; r++) { double f = m[r][c] / m[c][c]; for (int k = c; k < n; k++) m[r][k] -= f * m[c][k]; } } return det; }
    Matrix mul(Matrix o) { return new Matrix(IntStream.range(0, d.length).mapToObj(i -> IntStream.range(0, o.d[0].length).mapToDouble(j -> IntStream.range(0, o.d.length).mapToDouble(k -> d[i][k] * o.d[k][j]).sum()).toArray()).toArray(double[][]::new)); }
    Matrix pow(int e) { Matrix r = id(d.length), b = this; while (e > 0) { if ((e & 1) == 1) r = r.mul(b); b = b.mul(b); e >>= 1; } return r; }
    public String toString() { return Arrays.stream(d).map(r -> Arrays.stream(r).mapToObj(x -> String.format("%.4f", x)).collect(Collectors.joining(" "))).collect(Collectors.joining("\n")); }
    static double newton(double x) { double g = x; int it = 0; while (Math.abs(g * g - x) > 1e-12 * x && it++ < 100) g = (g + x / g) / 2; return g; }
    static float sumf(float... v) { float s = 0; for (float f : v) s += f; return s; }
    public static void main(String[] a) { Matrix m = new Matrix(new double[][]{{2, -1, 0.5}, {1.25, 3, -2}, {0, 1, 4}}); System.out.println(m.det()); System.out.println(m.pow(5)); System.out.println(newton(2) + " " + newton(1e10) + " " + sumf(0.1f, 0.2f, 0.3f) + " " + sumf());
        double s = 0; for (int i = 1; i <= 1000; i++) s += 1.0 / i; System.out.println(s); float f = 0; for (int i = 0; i < 1000; i++) f += 0.1f; System.out.println(f); System.out.println(Math.sin(1) + " " + Math.round(Math.exp(1) * 1e12) / 1e12 + " " + Math.log(10) + " " + Math.atan2(1, -1) + " " + Math.toDegrees(Math.PI) + " " + Math.tan(0.5)); int i = 3; i += 1.7; i *= 1.5f; long l = 10; l -= 0.5; System.out.println(i + " " + l); double[] v = {3, 1, 2}; Arrays.sort(v); System.out.println(Arrays.toString(v) + Arrays.stream(v).max().getAsDouble() + DoubleStream.of(v).average().orElse(0)); }
}
