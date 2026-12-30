using System;
using System.Collections.Generic;

// Custom number formats and what the standard library offers for single characters and missing keys.
static class Formats
{
    static void Main()
    {
        string[] formats = { "+0;-0", "+0;-0;zero", "+0.0;-0.0;0", "0;(0)", "#", "##", "#.##", "0.##", "0.0#", ".00", "#.00", "000", "00000.000", "#,#", "#,##0.00", "#,##0;(#,##0)", "0,0", "0,000.0#",
            "0%", "0.0%", "#0.##%", "0,", "0,,", "#,##0,", "0.0,", "0 'units'", "$#,##0.00", "\"n=\"0", "0\\%", "[0]", "(000) 000-0000", "00-00", "0;;", ";;'none'", "0.00;'neg' 0.00;'nil'", "0.000 kg", "x0y0z", "'only'", "0:00", "-0", "0.0.0", "#;#;#" };
        double[] doubles = { 0, 1, -1, 0.5, -0.5, 1.5, 2.5, 0.05, -0.004, 0.125, 12.345, -12.345, 1234.5, -1234567.891, 9.995, 99.99, 0.999, 1e10, 123456789012345678.0, 1e-7 };
        foreach (var f in formats)
        {
            Console.Write(f + " =>");
            foreach (var d in doubles) Console.Write(" " + d.ToString(f) + "|");
            foreach (var i in new[] { 0, 7, -42, 5551234, 1234567890 }) Console.Write(" " + i.ToString(f) + "|");
            foreach (var m in new[] { 0m, 1.005m, -2.50m, 98765.4321m }) Console.Write(" " + m.ToString(f) + "|");
            foreach (var l in new[] { 0L, -9000000000L }) Console.Write(" " + l.ToString(f) + "|");
            Console.WriteLine();
        }
        int delta = 4;
        Console.WriteLine($"{delta:+0;-0} {-delta:+0;-0} [{delta,6:+0;-0}] [{-delta,-6:+#;-#;0}] {0:+0;-0;±0} {0.256:0.0%}");
        Console.WriteLine(string.Format("{0:#,##0.00;(#,##0.00)} {1:00}", -1234.5, 7));

        string path = "/abc/", none = "";
        Console.WriteLine(path.StartsWith('/') + " " + path.EndsWith('/') + " " + path.StartsWith('a') + " " + none.StartsWith('/') + " " + none.EndsWith('/') + " " + !path.Contains('b') + " " + path.StartsWith("/a"));
        var ages = new Dictionary<string, int> { ["Ann"] = 31 };
        var notes = new Dictionary<string, string> { ["Ann"] = null, ["Bob"] = "x" };
        IReadOnlyDictionary<string, int> view = ages;
        Console.WriteLine(ages.GetValueOrDefault("Ann") + " " + ages.GetValueOrDefault("Bob") + " " + ages.GetValueOrDefault("Bob", -1) + " " + view.GetValueOrDefault("Zoe", 7) + " " + ages.Count);
        Console.WriteLine((notes.GetValueOrDefault("Ann", "other") ?? "null") + " " + (notes.GetValueOrDefault("Zed") ?? "null") + " " + notes.GetValueOrDefault("Zed", "other"));
        var totals = new Dictionary<char, double>();
        foreach (var c in "abca") totals[c] = totals.GetValueOrDefault(c) + 0.5;
        foreach (var t in totals) Console.Write(t.Key + "=" + t.Value + " ");
        Console.WriteLine();
    }
}
