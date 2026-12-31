using System;
public class Cs05Fact {
    public static long Fact(int n) {
        long r = 1;
        for (int i = 2; i <= n; i++) r *= i;
        return r;
    }
    public static void Main() {
        Console.WriteLine(Fact(12));
    }
}
