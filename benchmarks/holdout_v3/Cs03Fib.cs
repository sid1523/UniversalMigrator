using System;
public class Cs03Fib {
    public static long Fib(int n) {
        long a = 0, b = 1;
        for (int i = 0; i < n; i++) { long t = a + b; a = b; b = t; }
        return a;
    }
    public static void Main() {
        Console.WriteLine(Fib(30));
    }
}
