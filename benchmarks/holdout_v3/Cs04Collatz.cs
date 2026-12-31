using System;
public class Cs04Collatz {
    public static int Steps(int n) {
        int c = 0;
        while (n != 1) { n = (n % 2 == 0) ? (n / 2) : (3 * n + 1); c++; }
        return c;
    }
    public static void Main() {
        Console.WriteLine(Steps(27));
    }
}
