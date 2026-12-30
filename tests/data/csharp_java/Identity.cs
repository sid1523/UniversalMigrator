using System;
using System.Collections.Generic;
using System.Linq;

// Collections of .NET are equal only to themselves, also inside other collections and records.
record Tagged(string Name, List<int> Items);
class Ring : IEnumerable<int>
{
    public IEnumerator<int> GetEnumerator() { yield return 1; yield return 2; }
    System.Collections.IEnumerator System.Collections.IEnumerable.GetEnumerator() => GetEnumerator();
}
static class Identity
{
    static IEnumerable<int> One() { yield return 1; }
    static void Main()
    {
        var a = new List<int> { 1 }; var b = new List<int> { 1 };
        Console.WriteLine(a.Equals(b) + " " + a.Equals(a) + " " + (a == b) + " " + a.SequenceEqual(b) + " " + One().SequenceEqual(b));
        Console.WriteLine(new HashSet<List<int>> { a, b, a }.Count + " " + new List<List<int>> { a }.Contains(b) + " " + new List<List<int>> { a, b }.IndexOf(b));
        var held = new Dictionary<List<int>, int> { [a] = 1, [b] = 2 };
        a.Add(5);
        Console.WriteLine(held[a] + " " + held.Count);
        Console.WriteLine(new Tagged("x", a) == new Tagged("x", b));
        Console.WriteLine(new Tagged("x", a) == new Tagged("x", a));
        Console.WriteLine(new HashSet<int> { 1 }.Equals(new HashSet<int> { 1 }) + " " + new HashSet<int> { 1 }.SetEquals(new HashSet<int> { 1 }));
        var few = new HashSet<int> { 1, 2 };
        Console.WriteLine(few.IsSubsetOf(new[] { 3, 2, 1 }) + " " + few.IsSupersetOf(new[] { 2, 2 }) + " " + few.Overlaps(new List<int> { 5, 2 }) + " " + few.SetEquals(new[] { 2, 1, 1 }) + " " + few.IsSubsetOf(new[] { 1 }));
        Console.WriteLine(new Dictionary<int, int>().Equals(new Dictionary<int, int>()));
        Console.WriteLine(new Ring().Equals(new Ring()) + " " + One().Equals(One()) + " " + a.Where(x => x > 0).Equals(a.Where(x => x > 0)));
        Console.WriteLine(new[] { a.ToList(), a.ToList() }.Distinct().Count());
        var map = new Dictionary<int, string> { [1] = "old" }; var row = new List<int> { 1, 2 };
        Console.WriteLine((map[1] = "new") + map[1] + (row[0] = 9) + row[0] + (row[1] += 5));
        Console.WriteLine(new[] { a, a, b }.GroupBy(x => x).Count());
    }
}
