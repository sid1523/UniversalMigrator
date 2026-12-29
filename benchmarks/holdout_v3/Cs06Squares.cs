using System;
public class Cs06Squares {
    public static int SumSq(int n) {
        int s = 0;
        for (int i = 1; i <= n; i++) s += i * i;
        return s;
    }
    public static void Main() {
        Console.WriteLine(SumSq(15));
    }
}
