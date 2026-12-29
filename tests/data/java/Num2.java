import java.math.*;
import java.util.*;

public class Num2 {
    public static void main(String[] args) {
        BigDecimal a = new BigDecimal("1234567890.123456789012345678901234567890"), b = new BigDecimal("0.000000987654321");
        System.out.println(a.multiply(b) + " " + a.add(b) + " " + a.subtract(b).negate() + " " + b);
        System.out.println(a.divide(b, 10, RoundingMode.HALF_EVEN) + " " + new BigDecimal("1").divide(new BigDecimal("8")) + " " + new BigDecimal("100").divide(new BigDecimal("4")));
        try { BigDecimal.ONE.divide(new BigDecimal(3)); } catch (ArithmeticException e) { System.out.println(e.getMessage()); }
        System.out.println(new BigDecimal("2.50").equals(new BigDecimal("2.5")) + " " + new BigDecimal("2.50").compareTo(new BigDecimal("2.5")) + " " + new BigDecimal("2.50").hashCode() + " " + new BigDecimal("1E+5") + " " + new BigDecimal("1E+5").toPlainString() + " " + new BigDecimal("0.00000001234") + " " + new BigDecimal("1500").stripTrailingZeros() + " " + BigDecimal.valueOf(2.5) + " " + new BigDecimal(0.1));
        for (RoundingMode m : new RoundingMode[]{RoundingMode.UP, RoundingMode.DOWN, RoundingMode.HALF_UP, RoundingMode.HALF_EVEN, RoundingMode.HALF_DOWN, RoundingMode.CEILING, RoundingMode.FLOOR})
            System.out.print(new BigDecimal("-2.5").setScale(0, m) + "," + new BigDecimal("1.25").setScale(1, m) + " ");
        System.out.println();
        BigInteger f = BigInteger.ONE; for (int i = 2; i <= 40; i++) f = f.multiply(BigInteger.valueOf(i));
        System.out.println(f + " " + f.hashCode() + " " + f.bitLength() + " " + f.mod(BigInteger.valueOf(1000007)) + " " + f.toString(36) + " " + f.negate().shiftRight(100) + " " + f.longValue() + " " + f.gcd(BigInteger.TWO.pow(100)) + " " + BigInteger.valueOf(97).isProbablePrime(10));
        Random r = new Random(42); System.out.println(r.nextInt() + " " + r.nextInt(100) + " " + r.nextLong() + " " + r.nextDouble() + " " + r.nextBoolean() + " " + r.nextGaussian() + " " + r.nextInt(5, 10) + " " + r.nextFloat());
        List<Integer> l = new ArrayList<>(List.of(1, 2, 3, 4, 5, 6)); Collections.shuffle(l, new Random(7)); System.out.println(l);
        System.out.println(Integer.toBinaryString(-8) + " " + Integer.toHexString(255) + " " + Long.toHexString(-1L) + " " + Integer.reverse(1) + " " + Integer.toString(-255, 16) + " " + Integer.parseInt("-7f", 16) + " " + Long.parseLong("123456789012") + " " + Integer.MIN_VALUE / -1 + " " + Math.abs(Integer.MIN_VALUE) + " " + Long.numberOfTrailingZeros(64L) + " " + Integer.compareUnsigned(-1, 1) + " " + Integer.highestOneBit(100));
        System.out.println(Math.round(-2.5) + " " + Math.round(2.5) + " " + Math.rint(2.5) + " " + Math.floorMod(-7, 3) + " " + Math.floorDiv(-7, 3) + " " + Math.ceil(-0.5) + " " + Math.sqrt(-1) + " " + Math.hypot(3, 4) + " " + Math.cbrt(27) + " " + Math.signum(-2.0) + " " + Math.pow(0, 0) + " " + Math.max(-0.0, 0.0));
        System.out.println(String.format("%5d|%-5d|%05d|%,d|%x|%X|%o|%e|%.3f|%10.2f|%-10s|%S|%c|%b|%%|%n", 42, 42, 42, 1234567, 255, 255, 8, 12345.678, 3.14159, 2.5, "hi", "up", 'c', true).trim());
        System.out.println(1.0f / 3 + " " + 1.0 / 3 + " " + 100.0 + " " + 1e7 + " " + 1.0E-5 + " " + 123456789.0 + " " + (float) 1e10 + " " + Double.MIN_VALUE + " " + Double.MAX_VALUE + " " + (0.1 + 0.2) + " " + (0.1f + 0.2f) + " " + 3.0e-10f);
        System.out.println((int) 3.99 + " " + (int) -3.99 + " " + (int) 1e20 + " " + (long) 1e20 + " " + (int) Double.NaN + " " + (byte) 300 + " " + (byte) 300.7 + " " + (char) 97.5 + " " + (short) 1e6 + " " + (float) 16777217 + " " + (5 / 2) * 2.0);
        System.out.println(Double.compare(0.0, -0.0) + " " + Double.valueOf(Double.NaN).equals(Double.NaN) + " " + (Double.NaN == Double.NaN) + " " + Double.hashCode(1.5) + " " + Long.hashCode(1L << 33) + " " + Boolean.hashCode(true) + " " + "Aa".hashCode() + " " + Character.getNumericValue('7') + " " + Double.doubleToLongBits(1.0) + " " + Objects.hash(1, "a", 2.5, 'c', 3L));
        long h = 1125899906842597L; for (char c : "hash me".toCharArray()) h = 31 * h + c; System.out.println(h);
        try { Math.addExact(Integer.MAX_VALUE, 1); } catch (ArithmeticException e) { System.out.println(e.getMessage()); }
        try { Math.toIntExact(1L << 40); } catch (ArithmeticException e) { System.out.println(e.getMessage()); }
    }
}
