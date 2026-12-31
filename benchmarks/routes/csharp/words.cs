using System;
using System.Collections.Generic;

class Program
{
    static SortedDictionary<string, int> CountWords(string text)
    {
        var counts = new SortedDictionary<string, int>(StringComparer.Ordinal);
        foreach (var word in text.ToLowerInvariant().Split(' '))
        {
            var clean = word.Trim('.', ',', '!');
            if (clean.Length == 0) continue;
            counts.TryGetValue(clean, out var n);
            counts[clean] = n + 1;
        }
        return counts;
    }

    static void Main()
    {
        var counts = CountWords("The quick fox. The lazy dog! A quick, quick end.");
        var total = 0;
        foreach (var pair in counts)
        {
            Console.WriteLine($"{pair.Key}: {pair.Value}");
            total += pair.Value;
        }
        Console.WriteLine($"total {total}");
    }
}
