public class Java06ModPow {
    static long modPow(long b, long e, long m) {
        long r = 1 % m;
        b %= m;
        while (e > 0) {
            if ((e & 1) == 1) r = (r * b) % m;
            b = (b * b) % m;
            e >>= 1;
        }
        return r;
    }
    public static void main(String[] args) {
        System.out.println(modPow(5, 67, 1000000007L));
    }
}
