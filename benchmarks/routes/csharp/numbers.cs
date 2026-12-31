using System;
using System.Collections.Generic;

class Program
{
    static List<int> Primes(int limit)
    {
        var composite = new bool[limit + 1];
        var found = new List<int>();
        for (int n = 2; n <= limit; n++)
        {
            if (composite[n]) continue;
            found.Add(n);
            for (int m = n * n; m <= limit; m += n) composite[m] = true;
        }
        return found;
    }

    static int Gcd(int a, int b) => b == 0 ? a : Gcd(b, a % b);

    static int[,] Multiply(int[,] a, int[,] b)
    {
        var result = new int[a.GetLength(0), b.GetLength(1)];
        for (int i = 0; i < a.GetLength(0); i++)
            for (int j = 0; j < b.GetLength(1); j++)
                for (int k = 0; k < b.GetLength(0); k++)
                    result[i, j] += a[i, k] * b[k, j];
        return result;
    }

    static void Main()
    {
        Console.WriteLine(string.Join(", ", Primes(40)));
        Console.WriteLine($"{Gcd(84, 36)} {-7 / 2} {-7 % 3}");
        int hash = 17;
        for (int i = 0; i < 10; i++) hash = unchecked(hash * 31 + i);
        Console.WriteLine(hash);
        var product = Multiply(new int[,] { { 1, 2 }, { 3, 4 } }, new int[,] { { 5, 6 }, { 7, 8 } });
        for (int i = 0; i < 2; i++) Console.WriteLine($"{product[i, 0]} {product[i, 1]}");
    }
}
