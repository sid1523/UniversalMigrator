public class Java01Gcd {
    static int gcd(int a, int b) {
        while (b != 0) { int t = a % b; a = b; b = t; }
        return a;
    }
    public static void main(String[] args) {
        System.out.println(gcd(462, 1071));
    }
}
