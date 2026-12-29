using System;
public class Cs02Gcd {
    public static int Gcd(int a, int b) {
        while (b != 0) { int t = a % b; a = b; b = t; }
        return a;
    }
    public static void Main() {
        Console.WriteLine(Gcd(84, 30));
    }
}
