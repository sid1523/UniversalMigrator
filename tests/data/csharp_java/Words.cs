using System; using System.Collections.Generic; using System.Linq; using System.Text;
class Words
{
    static readonly char[] Seps = { ' ', ',', '.', '!' };
    static Dictionary<string, int> Count(string text)
    {
        var d = new Dictionary<string, int>();
        foreach (var raw in text.Split(Seps, StringSplitOptions.RemoveEmptyEntries))
        {
            var w = raw.ToLower();
            if (d.TryGetValue(w, out var n)) d[w] = n + 1; else d[w] = 1;
        }
        return d;
    }
    static string Caesar(string s, int k)
    {
        var sb = new StringBuilder();
        foreach (char c in s)
        {
            if (char.IsLetter(c)) { char b = char.IsUpper(c) ? 'A' : 'a'; sb.Append((char)((c - b + k + 26) % 26 + b)); }
            else sb.Append(c);
        }
        return sb.ToString();
    }
    static bool IsPal(string s) { int i = 0, j = s.Length - 1; while (i < j) { if (s[i++] != s[j--]) return false; } return true; }
    static void Main()
    {
        var c = Count("The cat, the dog. The end! A dog");
        foreach (var kv in c.OrderByDescending(p => p.Value).ThenBy(p => p.Key)) Console.WriteLine($"{kv.Key}: {kv.Value}");
        Console.WriteLine(Caesar("Hello, World", 3)); Console.WriteLine(Caesar(Caesar("Hello, World", 3), -3));
        Console.WriteLine(IsPal("racecar") + " " + IsPal("ab"));
        var groups = new[] { "apple", "avocado", "bean", "beet", "cod" }.GroupBy(w => w[0]);
        foreach (var g in groups) Console.WriteLine(g.Key + "=" + string.Join("/", g));
        Console.WriteLine(string.Join(",", Enumerable.Range(1, 5).Select(x => x * x).Where(x => x % 2 == 1)));
        Console.WriteLine(new[] { 3, 1, 2 }.Max() + " " + new List<double> { 1.5, 2.5 }.Average() + " " + new[] { 1, 2, 3 }.Aggregate((a, b) => a * b));
    }
}
