public class Cube {
    public static void main(String[] args) {
        long h = 0;
        for (int i = -300; i < 300; i++) h = h * 31 + Double.doubleToLongBits(Math.cbrt(i / 7.0)) + Double.doubleToLongBits(Math.cbrt(i * 1e-300));
        System.out.println(h + " " + Math.cbrt(27) + " " + Math.cbrt(1e-320) + " " + Math.cbrt(28.4));
        System.out.println(Double.longBitsToDouble(0x3ff8000000000000L) + " " + Double.longBitsToDouble(-1L) + " " + Double.longBitsToDouble(1L) + " " + Double.longBitsToDouble(0xfff0000000000000L));
    }
}
