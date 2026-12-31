public class Java04Primes {
    static boolean isPrime(int n) {
        if (n < 2) return false;
        for (int d = 2; d * d <= n; d++) if (n % d == 0) return false;
        return true;
    }
    public static void main(String[] args) {
        int c = 0;
        for (int i = 2; i <= 150; i++) if (isPrime(i)) c++;
        System.out.println(c);
    }
}
