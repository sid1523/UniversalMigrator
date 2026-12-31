import java.util.function.DoubleUnaryOperator;

/** The functions of Math that Java computes alike on every machine, to the last digit. */
public class Fdlibm {
    static final double[] SPECIAL = {0.0, -0.0, 1, -1, 0.5, -0.5, 1e-9, 5e-324, 1e-310, 1e22, 1e300, 709.7, 710.3, 711, -745, 22, 0.41422, Double.MAX_VALUE, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY, Double.NaN};
    static void show(String name, DoubleUnaryOperator f) {
        long h = 0;
        for (double x : SPECIAL) h = h * 31 + Double.doubleToLongBits(f.applyAsDouble(x));
        for (int i = 1; i < 2000; i++) {
            for (double x : new double[]{i / 997.0, -i * 1.37, i * 1e5 + 0.1, 1 + i * 1e-4, i * i * 1e9}) h = h * 31 + Double.doubleToLongBits(f.applyAsDouble(x));
        }
        System.out.println(name + " " + h + " " + f.applyAsDouble(0.7) + " " + f.applyAsDouble(1));
    }
    public static void main(String[] args) {
        show("asin", Math::asin); show("acos", Math::acos); show("atan", Math::atan);
        show("sinh", Math::sinh); show("cosh", Math::cosh); show("tanh", Math::tanh);
        show("expm1", Math::expm1); show("log1p", Math::log1p); show("cbrt", Math::cbrt);
        show("strict sin", StrictMath::sin); show("strict cos", StrictMath::cos); show("strict tan", StrictMath::tan);
        show("strict exp", StrictMath::exp); show("strict log", StrictMath::log); show("strict log10", StrictMath::log10);
        long h = 0;
        for (double y : SPECIAL) for (double x : SPECIAL) h = h * 31 + Double.doubleToLongBits(Math.atan2(y, x)) + Double.doubleToLongBits(StrictMath.pow(x, y));
        for (int i = -500; i < 500; i++) h = h * 31 + Double.doubleToLongBits(Math.atan2(i * 0.37, 100 - i)) + Double.doubleToLongBits(StrictMath.hypot(i * 0.37, 100 - i));
        System.out.println("atan2 " + h + " " + Math.atan2(1, 3));
    }
}
