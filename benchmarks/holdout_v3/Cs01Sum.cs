using System;
public class Cs01Sum {
    public static int Sum(int n) {
        int s = 0;
        for (int i = 1; i <= n; i++) s += i;
        return s;
    }
    public static void Main() {
        Console.WriteLine(Sum(100));
    }
}
